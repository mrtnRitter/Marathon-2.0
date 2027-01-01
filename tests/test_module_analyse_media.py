"""Tests for analysis's bounded ffprobe and ffmpeg pipe access."""

# IMPORTS
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import struct
import subprocess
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


def test_read_gray_frames_splits_chunks_and_maps_reference_video(tmp_path, monkeypatch):
    tools_dir, probe, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    probe.configure(monkeypatch, data={"format": {"duration": "1"}, "streams": [
        {"index": 7, "codec_type": "video", "duration": "1"},
        {"index": 1, "codec_type": "audio", "channels": 2, "duration": "1"},
    ]})
    reference = tmp_path / "reference source.mp4"
    reference.touch()
    pixels = bytes(range(8))
    ffmpeg.configure(monkeypatch, pcm=pixels, chunk_size=3)
    media = MediaAccess(job, tools_dir, source)
    calls = []
    popen = media_module.subprocess.Popen

    def record_popen(command, *args, **kwargs):
        calls.append(command)
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(media_module.subprocess, "Popen", record_popen)
    frames = list(media.read_gray_frames(None, width=2, height=2, rate=5, max_frames=2, input_path=reference))

    assert frames == [pixels[:4], pixels[4:]]
    command = calls[0]
    assert command[command.index("-i") + 1] == str(reference)
    assert command[command.index("-map") + 1] == "0:v:0"
    assert command[command.index("-vf") + 1] == "scale=2:2,format=gray"
    assert command[command.index("-frames:v") + 1] == "2"
    assert command[command.index("-f") + 1] == "rawvideo"
    assert command[command.index("-pix_fmt") + 1] == "gray"
    assert command[-1] == "-"
    ffmpeg.configure(monkeypatch, pcm=pixels, chunk_size=3)
    frames = list(media.read_gray_frames(7, width=2, height=2, rate=5, max_frames=2))
    assert frames == [pixels[:4], pixels[4:]]
    command = calls[1]
    assert command[command.index("-i") + 1] == str(source)
    assert command[command.index("-map") + 1] == "0:7"
    assert command[command.index("-vf") + 1] == "fps=5,scale=2:2,format=gray"
    media.close()


def test_real_static_png_produces_one_complete_gray_frame(tmp_path):
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path is None or ffprobe_path is None:
        pytest.skip("lokales FFmpeg und ffprobe werden benötigt")

    reference = tmp_path / "reference.png"
    subprocess.run([
        ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
        "-i", "color=c=red:s=80x60:r=1", "-frames:v", "1", str(reference),
    ], check=True, capture_output=True)
    tools_dir = Path(ffmpeg_path).parent
    job = ModuleJob(str(reference), {}, threading.Event(), tool_path=lambda _: tools_dir)
    media = MediaAccess(job, tools_dir, reference)
    try:
        frames = list(media.read_gray_frames(
            None, width=64, height=64, rate=5, max_frames=1, input_path=reference,
        ))
        assert len(frames) == 1
        assert len(frames[0]) == 64 * 64
    finally:
        media.close()


def test_read_gray_frames_rejects_invalid_arguments_before_starting_ffmpeg(tmp_path, monkeypatch):
    tools_dir, _, _, source, _, job = _setup(tmp_path, monkeypatch)
    media = MediaAccess(job, tools_dir, source)
    calls = []
    popen = media_module.subprocess.Popen

    def record_popen(command, *args, **kwargs):
        calls.append(command)
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(media_module.subprocess, "Popen", record_popen)
    invalid = (
        {"width": 0}, {"width": 321}, {"height": 0}, {"height": 321},
        {"rate": 0}, {"rate": 26}, {"rate": 1.5}, {"width": True},
        {"max_frames": 0}, {"max_frames": 601},
    )
    for override in invalid:
        arguments = {"stream_index": 0, "width": 2, "height": 2, "rate": 5, "max_frames": 2}
        arguments.update(override)
        with pytest.raises(ValueError):
            list(media.read_gray_frames(**arguments))
    with pytest.raises(ValueError):
        list(media.read_gray_frames(-1, width=2, height=2, rate=5, max_frames=2))
    with pytest.raises(ValueError):
        list(media.read_gray_frames(True, width=2, height=2, rate=5, max_frames=2))
    assert calls == []
    media.close()


@pytest.mark.parametrize(
    ("pixels", "chunk_size", "message"),
    [
        (b"abcde", 2, "unvollständige Graubild-Frames"),
        (b"abcdefghijkl", 3, "mehr Graubild-Frames"),
    ],
)
def test_read_gray_frames_rejects_partial_or_excess_output(tmp_path, monkeypatch, pixels, chunk_size, message):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, pcm=pixels, chunk_size=chunk_size)
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(MediaDecodeError, match=message):
        list(media.read_gray_frames(0, width=2, height=2, rate=1, max_frames=2))
    media.close()
    _assert_process_gone(ffmpeg.pid_path)


def test_stop_during_gray_frame_read_terminates_process_and_raises_job_stopped(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, stop, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="stream", pcm=b"\0" * 2_000_000, chunk_size=128, chunk_delay_s=0.02)
    media = MediaAccess(job, tools_dir, source)

    def read_all():
        return list(media.read_gray_frames(0, width=320, height=320, rate=1, max_frames=600))

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(read_all)
        time.sleep(0.1)
        stop.set()
        with pytest.raises(JobStopped):
            future.result(timeout=8)
    media.close()
    _assert_process_gone(ffmpeg.pid_path)


def test_gray_frame_no_data_times_out_and_kills_process(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="no_data")
    monkeypatch.setattr(media_module, "stall_timeout_s", 0.1)
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(RetryableError, match="ffmpeg reagiert nicht mehr"):
        list(media.read_gray_frames(0, width=2, height=2, rate=1, max_frames=2))
    media.close()
    _assert_process_gone(ffmpeg.pid_path)


def test_closing_gray_frame_generator_releases_process_and_reader(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, pcm=b"abcd" * 100, chunk_size=4, chunk_delay_s=0.02)
    media = MediaAccess(job, tools_dir, source, progress=lambda _: pytest.fail("unexpected progress callback"))
    frames = media.read_gray_frames(0, width=2, height=2, rate=1, max_frames=100)
    assert next(frames) == b"abcd"
    frames.close()
    assert media._active_process is None
    assert media._active_reader is None
    _assert_process_gone(ffmpeg.pid_path)
    media.close()


def test_gray_frame_ffmpeg_failure_is_reported_and_reaped(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg, source, _, job = _setup(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="error", pcm=b"abcd")
    media = MediaAccess(job, tools_dir, source)
    with pytest.raises(MediaDecodeError, match="last ffmpeg line"):
        list(media.read_gray_frames(0, width=2, height=2, rate=1, max_frames=1))
    media.close()
    _assert_process_gone(ffmpeg.pid_path)
