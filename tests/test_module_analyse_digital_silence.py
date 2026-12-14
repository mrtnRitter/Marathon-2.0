"""Contract tests for per-channel digital_silence analysis checks."""

# IMPORTS
import math
from pathlib import Path
import threading

import numpy as np

from marathon.modules._job import ModuleJob
from marathon.modules.analyse import run as analyse_run
from marathon.modules.analyse.digital_silence import check
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
class FakeMedia:
    def __init__(self, probe, pcm_by_stream, duration=None):
        self.probe = probe
        self.duration = duration
        self.pcm_by_stream = pcm_by_stream

    def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
        data = self.pcm_by_stream[stream_index]
        chunk_bytes = 32 * 1024
        return (data[offset:offset + chunk_bytes] for offset in range(0, len(data), chunk_bytes))


def pcm(*channels):
    return np.stack(channels, axis=1).astype("<f4").tobytes()


def sine(amplitude, frames=48000, rate=48000):
    return amplitude * np.sin(2 * math.pi * 440 * np.arange(frames) / rate)


def test_sine_passes_and_low_level_noise_is_below_threshold():
    probe = {"streams": [{"index": 1, "codec_type": "audio", "channels": 1}]}
    profile = {"threshold": "-20dB", "min_active": "100%", "window": "1s"}
    passed = check(probe, profile, FakeMedia(probe, {1: pcm(sine(0.5))}, 1.0))
    assert not passed.failures
    assert "Kanal 1 Ton=100.00%" in passed.info[0]
    quiet = check(probe, {"threshold": "-60dB", "min_active": "1%", "window": "1s"},
                  FakeMedia(probe, {1: pcm(np.full(48000, 0.0005))}, 1.0))
    assert dict(quiet.failures[0]) == {
        "criterion": "min_active", "expected": "≥ 1%", "actual": "0.00%", "stream": 1, "channel": 1,
    }


def test_silence_is_checked_per_channel_with_weighted_partial_window():
    probe = {"streams": [{"index": 4, "codec_type": "audio", "channels": 2}]}
    samples = pcm(np.ones(72000, dtype=np.float32) * 0.5,
                  np.concatenate((np.ones(48000, dtype=np.float32) * 0.5, np.zeros(24000, dtype=np.float32))))
    result = check(probe, {"threshold": "-20dBFS", "min_active": "70%", "window": "1s"},
                   FakeMedia(probe, {4: samples}, 1.5))
    assert len(result.failures) == 1
    assert dict(result.failures[0]) == {
        "criterion": "min_active", "expected": "≥ 70%", "actual": "66.67%", "stream": 4, "channel": 2,
    }
    assert "Kanal 1 Ton=100.00%" in result.info[0]


def test_multiple_audio_streams_and_no_audio_stream():
    probe = {"streams": [
        {"index": 1, "codec_type": "audio", "channels": 1},
        {"index": 2, "codec_type": "audio", "channels": 1},
    ]}
    profile = {"threshold": -30, "min_active": 50, "window": 0.5}
    result = check(probe, profile, FakeMedia(probe, {1: pcm(sine(0.5)), 2: pcm(np.zeros(48000))}, 1.0))
    assert [failure["stream"] for failure in result.failures] == [2]
    missing = check({"streams": []}, profile, FakeMedia({"streams": []}, {}))
    assert dict(missing.failures[0]) == {"criterion": "stream", "expected": "audio", "actual": "keiner"}


def test_profile_units_are_parsed_and_invalid_values_name_the_entry():
    probe = {"streams": [{"index": 0, "codec_type": "audio", "channels": 1}]}
    valid = check(probe, {"threshold": "-60dB", "min_active": "1%", "window": "1s"},
                  FakeMedia(probe, {0: pcm(np.zeros(48000))}, 1.0))
    assert valid.failures
    try:
        check(probe, {"threshold": "loud", "min_active": "1%"}, FakeMedia(probe, {0: pcm(np.zeros(48000))}))
    except ValueError as error:
        assert "threshold" in str(error)
    else:
        raise AssertionError("invalid threshold must raise ValueError")


def test_digital_silence_runs_through_fake_media_tools_and_reports_failure(tmp_path, monkeypatch):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    probe = FakeFFprobe(tools_dir)
    ffmpeg = FakeFFmpeg(tools_dir)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    probe_data = {"format": {"duration": "1"}, "streams": [
        {"index": 1, "codec_type": "audio", "channels": 1, "sample_rate": "48000", "duration": "1"},
    ]}
    probe.configure(monkeypatch, data=probe_data)
    ffmpeg.configure(monkeypatch, pcm=pcm(np.zeros(48000)))
    settings = {"plan": [{"id": "r_silence", "tool": "digital_silence", "profile": {"id": "p_silence", "revision": 1}, "must_fail": "Nein"}],
                "_profiles": {"p_silence": {"name": "Keine Stille", "revision": 1,
                "values": {"tool": "digital_silence", "threshold": "-60dB", "min_active": "1%", "window": "1s"}}}}
    job = ModuleJob(str(source), settings, threading.Event(), tool_path=lambda _: tools_dir)
    result = analyse_run(job)
    assert result.output == "failed"
    assert result.report["checks"][0]["failures"] == [{
        "criterion": "min_active", "expected": "≥ 1%", "actual": "0.00%", "stream": 1, "channel": 1,
    }]
