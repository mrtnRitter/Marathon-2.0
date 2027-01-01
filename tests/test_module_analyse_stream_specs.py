"""Contract tests for stream_specs analysis checks."""

# IMPORTS
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from marathon.modules._job import JobStopped, ModuleJob, RetryableError
from marathon.modules.analyse.media import MediaAccess
from marathon.modules.analyse import run as analyse_run
from marathon.modules.analyse.plan import CheckResult
from marathon.modules.analyse import stream_specs
from marathon.modules.analyse.stream_specs import check
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
class FakeMedia:
    def __init__(self, probe, duration=2.0):
        self.probe = probe
        self.duration = duration

    def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
        return iter(())


def test_all_video_streams_match_rational_fps_and_report_measurements():
    probe = {"format": {"bit_rate": "10000000"}, "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "h264", "width": 1920,
         "height": 1080, "field_order": "progressive", "r_frame_rate": "24000/1001"},
        {"index": 1, "codec_type": "video", "codec_name": "h264", "width": 1920,
         "height": 1080, "field_order": "progressive", "r_frame_rate": "25/1"},
    ]}
    profile = {"tool": "stream_specs", "stream": "video", "codec": "h264", "width": 1920,
               "height": 1080, "scan": "progressive", "fps": [23.976, 25],
               "bitrate": {"min": "9M", "max": "11M"}}
    result = check(probe, profile, FakeMedia(probe))
    assert result == CheckResult(info=("2 video-Stream(s) geprüft, Bitrate aus Datei",))


def test_stream_specs_reports_each_deviation_and_missing_stream():
    probe = {"streams": [{"index": 3, "codec_type": "video", "codec_name": "mpeg2video",
                          "width": 1280, "height": 720, "field_order": "tt", "r_frame_rate": "30/1"}]}
    profile = {"stream": "video", "codec": "h264", "width": 1920, "height": 1080,
               "scan": "progressive", "field_order": "progressive", "fps": [24]}
    result = check(probe, profile, FakeMedia(probe))
    assert [dict(failure) for failure in result.failures] == [
        {"criterion": "codec", "expected": "h264", "actual": "mpeg2video", "stream": 3},
        {"criterion": "width", "expected": "1920", "actual": "1280", "stream": 3},
        {"criterion": "height", "expected": "1080", "actual": "720", "stream": 3},
        {"criterion": "scan", "expected": "progressive", "actual": "interlaced", "stream": 3},
        {"criterion": "field_order", "expected": "progressive", "actual": "tt", "stream": 3},
        {"criterion": "fps", "expected": "24", "actual": "30", "stream": 3},
    ]
    absent = check({"streams": []}, profile, FakeMedia({"streams": []}))
    assert dict(absent.failures[0]) == {
        "criterion": "stream", "expected": "video", "actual": "keiner",
    }


def test_file_bitrate_prefers_stream_rate_then_format_rate():
    probe = {"format": {"bit_rate": "250000"}, "streams": [
        {"index": 0, "codec_type": "audio", "bit_rate": "160000"},
        {"index": 1, "codec_type": "audio"},
    ]}
    result = check(probe, {"stream": "audio", "bitrate": {"min": "200k", "max": "300k"}}, FakeMedia(probe))
    assert [dict(failure) for failure in result.failures] == [{
        "criterion": "bitrate", "expected": "200k bis 300k", "actual": "160k", "stream": 0,
    }]
    assert result.info == ("2 audio-Stream(s) geprüft, Bitrate aus Datei", "Stream 0 Ist-Werte: bitrate=160k")


def test_measured_bitrate_uses_ffprobe_packet_sizes(monkeypatch, tmp_path):
    import marathon.modules.analyse.stream_specs as module

    calls = []

    class Completed:
        returncode = 0
        stdout = None
        stderr = None

        def communicate(self, timeout):
            return b"stream_index=0|size=100|pts_time=0.5\nstream_index=0|size=150|pts_time=1.5\n", b""

        def poll(self):
            return self.returncode

    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: (calls.append((args, kwargs)) or Completed()))
    probe = {"format": {"duration": "2"}, "streams": [{"index": 0, "codec_type": "video"}]}
    media = FakeMedia(probe, 2.0)
    media.ffmpeg_dir = tmp_path
    media.file = tmp_path / "asset.mp4"
    executable = tmp_path / "ffprobe"
    executable.write_text("", encoding="utf-8")
    result = check(probe, {"stream": "video", "bitrate_source": "measured", "bitrate": {"min": "900", "max": "1100"}}, media)
    assert not result.failures
    assert "Bitrate aus Messung" in result.info[0]
    assert calls and calls[0][1]["stdout"] == subprocess.PIPE


def test_measured_bitrate_stops_ffprobe_when_job_is_cancelled(monkeypatch, tmp_path):
    import marathon.modules.analyse.stream_specs as module

    probe = {"streams": [{"index": 0, "codec_type": "video"}]}
    media = FakeMedia(probe, 2.0)
    media.ffmpeg_dir = tmp_path
    media.file = tmp_path / "asset.mp4"
    media.job = SimpleNamespace(stop=threading.Event())
    (tmp_path / "ffprobe").write_text("", encoding="utf-8")

    class HangingProbe:
        returncode = None
        stdout = None
        stderr = None

        def communicate(self, timeout):
            media.job.stop.set()
            raise subprocess.TimeoutExpired("ffprobe", timeout)

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -15

        def wait(self, timeout):
            return self.returncode

    process = HangingProbe()
    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: process)
    with pytest.raises(JobStopped):
        check(probe, {"stream": "video", "bitrate_source": "measured", "bitrate": 1}, media)
    assert process.returncode == -15


def _media_with_fake_tools(tmp_path, monkeypatch):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    probe = FakeFFprobe(tools_dir)
    FakeFFmpeg(tools_dir)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    job = ModuleJob(str(source), {}, threading.Event(), tool_path=lambda _: tools_dir)
    media = MediaAccess(job, tools_dir, source)
    return probe, media


def _measured_profile():
    return {"stream": "video", "bitrate_source": "measured", "bitrate": {"min": "900", "max": "1100"}}


def _wait_for_pid(pid_path):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not pid_path.exists():
        time.sleep(0.02)
    assert pid_path.exists()


def _assert_process_gone(pid_path):
    if os.name == "nt" or not pid_path.exists():
        return
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_path.read_text()), 0)


def test_hanging_measured_ffprobe_times_out_as_retryable(tmp_path, monkeypatch):
    import marathon.modules.analyse.stream_specs as module

    probe, media = _media_with_fake_tools(tmp_path, monkeypatch)
    probe.configure(monkeypatch, mode="hang")
    monkeypatch.setattr(module, "probe_timeout_s", 0.1)
    started = time.monotonic()
    with pytest.raises(RetryableError, match="ffprobe antwortet nicht"):
        check(media.probe, _measured_profile(), media)
    assert time.monotonic() - started < 3
    _assert_process_gone(probe.pid_path)
    media.close()


def test_hanging_measured_ffprobe_keeps_retryable_when_kill_and_wait_fail(tmp_path, monkeypatch):
    import marathon.modules.analyse.stream_specs as module

    probe, media = _media_with_fake_tools(tmp_path, monkeypatch)
    probe.configure(monkeypatch, mode="hang")
    monkeypatch.setattr(module, "probe_timeout_s", 0.1)
    real_popen = module.subprocess.Popen
    calls = []

    class FailingStop:
        def __init__(self, process):
            self.process = process

        def __getattr__(self, name):
            return getattr(self.process, name)

        def kill(self):
            calls.append(("kill", None))
            raise OSError("simulated kill failure")

        def terminate(self):
            calls.append(("terminate", None))
            return self.process.terminate()

        def wait(self, timeout=None):
            calls.append(("wait", timeout))
            if sum(name == "wait" for name, _ in calls) == 1:
                raise subprocess.TimeoutExpired("ffprobe", timeout)
            return self.process.wait(timeout=timeout)

    process_holder = []

    def popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        process_holder.append(process)
        return FailingStop(process)

    monkeypatch.setattr(module.subprocess, "Popen", popen)
    started = time.monotonic()
    try:
        with pytest.raises(RetryableError, match="ffprobe antwortet nicht"):
            check(media.probe, _measured_profile(), media)
        assert time.monotonic() - started < 3
        assert calls[0][0] == "kill" and ("terminate", None) in calls
        assert process_holder[0].poll() is not None
    finally:
        process = process_holder[0]
        try:
            process.kill()
        except OSError:
            pass
        process.communicate(timeout=3)
        media.close()


def test_hanging_measured_ffprobe_observes_job_stop(tmp_path, monkeypatch):
    probe, media = _media_with_fake_tools(tmp_path, monkeypatch)
    probe.pid_path.unlink(missing_ok=True)
    probe.configure(monkeypatch, mode="hang")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(check, media.probe, _measured_profile(), media)
        _wait_for_pid(probe.pid_path)
        media.job.stop.set()
        with pytest.raises(JobStopped):
            future.result(timeout=8)
    _assert_process_gone(probe.pid_path)
    media.close()


def test_stream_specs_runs_through_fake_ffprobe_and_reports_result(tmp_path, monkeypatch):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    probe = FakeFFprobe(tools_dir)
    FakeFFmpeg(tools_dir)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    data = {"format": {"duration": "1", "bit_rate": "10000000"}, "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
         "field_order": "progressive", "r_frame_rate": "25/1", "duration": "1"},
    ]}
    probe.configure(monkeypatch, data=data)
    settings = {"plan": [{"id": "r_one", "tool": "stream_specs", "profile": {"id": "p_video", "revision": 1}}],
                "_profiles": {"p_video": {"name": "Video 1080p", "revision": 1,
                "values": {"tool": "stream_specs", "stream": "video", "bitrate_source": "file"}}}}
    job = ModuleJob(str(source), settings, threading.Event(), tool_path=lambda _: tools_dir)
    result = analyse_run(job)
    assert result.output == "measured"
    assert result.report is None
    track = result.metadata["analysis"]["video"]["tracks"][0]
    assert track["codec"] == "h264"
    assert type(track["width"]) is int and track["width"] == 1920


def test_measure_projects_audio_tracks_in_type_order():
    probe = {"streams": [
        {"index": 4, "codec_type": "audio", "codec_name": "aac", "bit_rate": "128000",
         "duration": "2.5", "channels": 2, "sample_rate": "48000", "channel_layout": "stereo"},
        {"index": 2, "codec_type": "video", "codec_name": "h264"},
        {"index": 7, "codec_type": "audio", "codec_name": "flac", "channels": 6,
         "sample_rate": "96000", "channel_layout": "5.1"},
    ]}
    result = stream_specs.measure(probe, {"stream": "audio"}, FakeMedia(probe))
    assert result == {"tracks": [
        {"track_index": 0, "stream_index": 4, "codec": "aac", "bitrate_bps": 128000,
         "duration_s": 2.5, "channels": 2, "sample_rate_hz": 48000, "channel_layout": "stereo"},
        {"track_index": 1, "stream_index": 7, "codec": "flac", "channels": 6,
         "sample_rate_hz": 96000, "channel_layout": "5.1"},
    ]}


def test_measure_projects_video_rates_and_scan_without_format_fallback():
    probe = {"format": {"bit_rate": "9000000", "duration": "90"}, "streams": [{
        "index": 3, "codec_type": "video", "codec_name": "h264", "bit_rate": "4000000",
        "duration": "12", "width": 1920, "height": 1080, "avg_frame_rate": "25/1",
        "r_frame_rate": "50/2", "field_order": "tt", "pix_fmt": "yuv420p",
    }]}
    result = stream_specs.measure(probe, {"stream": "video"}, FakeMedia(probe))
    assert result == {"tracks": [{
        "track_index": 0, "stream_index": 3, "codec": "h264", "bitrate_bps": 4000000,
        "duration_s": 12.0, "width": 1920, "height": 1080, "avg_frame_rate_fps": 25.0,
        "r_frame_rate_fps": 25.0, "field_order": "tt", "scan": "interlaced", "pixel_format": "yuv420p",
    }]}


def test_measure_omits_missing_uninterpretable_and_nonfinite_values():
    probe = {"format": {"bit_rate": "123456"}, "streams": [{
        "index": "not-an-index", "codec_type": "video", "codec_name": " ", "bit_rate": "nan",
        "duration": "inf", "width": "1920px", "height": float("inf"), "avg_frame_rate": "0/0",
        "r_frame_rate": None, "field_order": "unknown-value", "pix_fmt": [],
    }]}
    result = stream_specs.measure(probe, {"stream": "video"}, FakeMedia(probe))
    assert result == {"tracks": [{"track_index": 0, "field_order": "unknown-value"}]}


def test_measure_with_no_matching_tracks_does_not_measure_bitrate(monkeypatch):
    calls = []
    monkeypatch.setattr(stream_specs, "_measure_bitrates", lambda *args: calls.append(args) or {})
    probe = {"format": {"bit_rate": "123456"}, "streams": [{"codec_type": "video"}]}
    assert stream_specs.measure(probe, {"stream": "audio", "bitrate_source": "measured"}, FakeMedia(probe)) == {"tracks": []}
    assert calls == []


def test_measured_bitrate_calls_existing_measurement_once(monkeypatch):
    calls = []

    def measure_bitrates(streams, media, stream_type):
        calls.append((streams, media, stream_type))
        return {4: 64000, 7: float("nan")}

    monkeypatch.setattr(stream_specs, "_measure_bitrates", measure_bitrates)
    probe = {"streams": [
        {"index": 4, "codec_type": "audio", "bit_rate": "128000"},
        {"index": 7, "codec_type": "audio"},
    ]}
    media = FakeMedia(probe)
    assert stream_specs.measure(probe, {"stream": "audio", "bitrate_source": "measured"}, media) == {
        "tracks": [{"track_index": 0, "stream_index": 4, "bitrate_bps": 64000},
                   {"track_index": 1, "stream_index": 7}]
    }
    assert calls == [(probe["streams"], media, "audio")]


def test_measure_omits_bitrate_without_positive_packet_sizes(monkeypatch, tmp_path):
    class Completed:
        returncode = 0
        stdout = None
        stderr = None

        def communicate(self, timeout):
            return b"stream_index=0|size=0\nstream_index=0|size=-12\nstream_index=0|size=invalid\n", b""

        def poll(self):
            return self.returncode

    monkeypatch.setattr(stream_specs.subprocess, "Popen", lambda *args, **kwargs: Completed())
    probe = {
        "format": {"bit_rate": "192000"},
        "streams": [{"index": 0, "codec_type": "video", "bit_rate": "64000", "duration": "2"}],
    }
    media = FakeMedia(probe, 2.0)
    media.ffmpeg_dir = tmp_path
    media.file = tmp_path / "asset.mp4"
    (tmp_path / "ffprobe").write_text("", encoding="utf-8")

    result = stream_specs.measure(probe, {"stream": "video", "bitrate_source": "measured"}, media)

    assert result == {"tracks": [{"track_index": 0, "stream_index": 0, "duration_s": 2.0}]}
