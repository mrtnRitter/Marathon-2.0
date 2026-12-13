"""Tests for EBU R128 metadata parsing and the ffmpeg filter pipe."""

# IMPORTS
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import threading
import time

import pytest

from marathon.modules._job import JobStopped, ModuleJob, RetryableError
from marathon.modules.analyse.media import MediaAccess, MediaDecodeError
import marathon.modules.analyse.media as media_module
from marathon.modules.analyse._loudness import measure_loudness
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
class FakeLines:
    def __init__(self, lines):
        self.lines = lines

    def read_filter_lines(self, stream_index, audio_filter):
        assert stream_index == 1
        assert audio_filter == "ebur128=peak=true:metadata=1,ametadata=mode=print:file=-"
        yield from self.lines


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


# TESTS
def test_loudness_parser_extracts_integrated_true_peaks_and_progress():
    media = FakeLines([
        "frame:1 pts_time:0.5 lavfi.r128.I=-24.5",
        "lavfi.r128.true_peaks_ch0=0.5",
        "frame:2 pts_time:1.0 lavfi.r128.I=-23.0",
        "lavfi.r128.true_peaks_ch1=0.9",
    ])
    progress = []
    measured = measure_loudness(media, {"index": 1, "channels": 2}, progress.append)
    assert measured.integrated == -23.0
    assert measured.true_peaks == (0.5, 0.9)
    assert progress == [0.5, 1.0]


def test_loudness_gate_classifies_minus_seventy_as_unmeasurable():
    measured = measure_loudness(FakeLines(["lavfi.r128.I=-71.0", "lavfi.r128.true_peaks_ch0=0.1"]),
                                {"index": 1, "channels": 1}, lambda _: None)
    assert measured.integrated is None
    assert measured.true_peaks == (0.1,)


def test_read_filter_lines_with_fake_ffmpeg_returns_lines_and_cleans_up(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, pcm=b"frame:0 pts_time:0.5\nlavfi.r128.I=-20.0\n")
    media = MediaAccess(job, tools_dir, source)
    assert list(media.read_filter_lines(1, "ebur128=peak=true:metadata=1,ametadata=mode=print:file=-")) == [
        "frame:0 pts_time:0.5", "lavfi.r128.I=-20.0",
    ]
    assert media._active_process is None
    _assert_process_gone(ffmpeg.pid_path)
    media.close()


def test_read_filter_lines_accepts_delayed_output(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="delayed", delay_s=0.05,
                     pcm=b"lavfi.r128.I=-20.0\n")
    media = MediaAccess(job, tools_dir, source)
    assert list(media.read_filter_lines(1, "anull")) == ["lavfi.r128.I=-20.0"]
    media.close()


def test_read_filter_lines_stops_process_and_cleans_up(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, stop, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="hang")
    media = MediaAccess(job, tools_dir, source)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(lambda: list(media.read_filter_lines(1, "anull")))
        deadline = time.monotonic() + 3
        while not ffmpeg.pid_path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        stop.set()
        with pytest.raises(JobStopped):
            future.result(timeout=8)
    assert media._active_process is None
    _assert_process_gone(ffmpeg.pid_path)


def test_read_filter_lines_stall_is_retryable_and_cleans_up(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="no_data")
    monkeypatch.setattr(media_module, "stall_timeout_s", 0.1)
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(RetryableError, match="ffmpeg reagiert nicht mehr"):
        list(media.read_filter_lines(1, "anull"))
    assert media._active_process is None
    _assert_process_gone(ffmpeg.pid_path)


def test_read_filter_lines_nonzero_exit_reports_last_stderr_line(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="error", pcm=b"lavfi.r128.I=-20.0\n")
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(MediaDecodeError, match="last ffmpeg line"):
        list(media.read_filter_lines(1, "anull"))
    assert media._active_process is None
    _assert_process_gone(ffmpeg.pid_path)
