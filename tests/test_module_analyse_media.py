"""Tests for analysis's bounded ffprobe and ffmpeg pipe access."""

# IMPORTS
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import struct
import threading
import time

import pytest

from marathon.modules._job import JobStopped, ModuleJob, RetryableError
from marathon.modules.analyse.media import MediaAccess, MediaDecodeError
import marathon.modules.analyse.media as media_module
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
def _setup(tmp_path, monkeypatch):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    probe = FakeFFprobe(tools_dir)
    ffmpeg = FakeFFmpeg(tools_dir)
    source = tmp_path / "asset.mp4"
    source.touch()
    stop = threading.Event()
    job = ModuleJob(str(source), {}, stop, tool_path=lambda _: tools_dir)
    return tools_dir, probe, ffmpeg, source, stop, job


def _assert_process_gone(pid_path):
    if os.name == "nt" or not pid_path.exists():
        return
    pid = int(pid_path.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_media_probe_and_pcm_return_interleaved_float32(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    pcm = struct.pack("<4f", 0.25, -0.25, 0.5, -0.5)
    ffmpeg.configure(monkeypatch, pcm=pcm)
    media = MediaAccess(job, tools_dir, source)
    assert media.duration == 1.0
    assert b"".join(media.read_pcm(1, sample_rate=2, chunk_s=0.5)) == pcm
    media.close()


def test_ffprobe_timeout_is_retryable_and_reaps_process(tmp_path, monkeypatch):
    tools_dir, probe, _, source, _, job = _setup(tmp_path, monkeypatch)
    probe.configure(monkeypatch, mode="hang")
    monkeypatch.setattr(media_module, "probe_timeout_s", 0.1)
    with pytest.raises(RetryableError, match="ffprobe antwortet nicht"):
        MediaAccess(job, tools_dir, source)
    _assert_process_gone(probe.pid_path)


def test_delayed_ffprobe_and_pcm_are_accepted(tmp_path, monkeypatch):
    tools_dir, probe, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    probe.configure(monkeypatch, mode="delayed", delay_s=0.05)
    pcm = struct.pack("<4f", 1.0, -1.0, 0.5, -0.5)
    ffmpeg.configure(monkeypatch, mode="delayed", delay_s=0.05, pcm=pcm)
    media = MediaAccess(job, tools_dir, source)
    assert b"".join(media.read_pcm(1, sample_rate=2, chunk_s=0.5)) == pcm
    media.close()


def test_stop_during_pcm_read_terminates_process_and_raises_job_stopped(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, stop, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="stream", pcm=b"\0" * 2_000_000, chunk_size=128, chunk_delay_s=0.02)
    media = MediaAccess(job, tools_dir, source)

    def read_all():
        return list(media.read_pcm(1, sample_rate=48000, chunk_s=0.01))

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(read_all)
        time.sleep(0.1)
        stop.set()
        with pytest.raises(JobStopped):
            future.result(timeout=8)
    media.close()
    _assert_process_gone(ffmpeg.pid_path)


def test_no_pcm_data_times_out_and_kills_process(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="no_data")
    monkeypatch.setattr(media_module, "stall_timeout_s", 0.1)
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(RetryableError, match="ffmpeg reagiert nicht mehr"):
        list(media.read_pcm(1, sample_rate=48000, chunk_s=0.01))
    media.close()
    _assert_process_gone(ffmpeg.pid_path)


def test_ffmpeg_nonzero_exit_reports_last_stderr_line(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="error", pcm=struct.pack("<4f", 0.0, 0.0, 0.0, 0.0))
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(MediaDecodeError, match="last ffmpeg line"):
        list(media.read_pcm(1, sample_rate=2, chunk_s=0.5))
    media.close()
    _assert_process_gone(ffmpeg.pid_path)
