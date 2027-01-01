"""Contract tests for per-channel digital_silence analysis checks."""

# IMPORTS
import math
from pathlib import Path
import threading

import numpy as np
import pytest

from marathon.modules._job import JobStopped, ModuleJob
from marathon.modules.analyse import run as analyse_run
from marathon.modules.analyse.media import MediaDecodeError
from marathon.modules.analyse.digital_silence import check, measure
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


def test_digital_silence_runs_through_fake_media_tools_and_reports_typed_measurement(tmp_path, monkeypatch):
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
    settings = {"plan": [{"id": "r_silence", "tool": "digital_silence", "profile": {"id": "p_silence", "revision": 1}}],
                "_profiles": {"p_silence": {"name": "Digitale Stille", "revision": 1,
                "values": {"tool": "digital_silence", "threshold": "-60dB", "window": "1s"}}}}
    job = ModuleJob(str(source), settings, threading.Event(), tool_path=lambda _: tools_dir)
    result = analyse_run(job)
    assert result.output == "measured"
    assert result.report is None
    channel = result.metadata["analysis"]["audio"]["tracks"][0]["channel_measurements"][0]
    assert type(channel["active_percent"]) is float and channel["active_percent"] == 0.0
    assert channel["digital_silence"] is True


class RecordingMedia(FakeMedia):
    def __init__(self, probe, pcm_by_stream=None, error=None):
        super().__init__(probe, pcm_by_stream or {})
        self.error = error
        self.reads = []

    def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
        self.reads.append(stream_index)
        if self.error is not None:
            raise self.error
        yield from super().read_pcm(stream_index, sample_rate, chunk_s)


def test_measure_returns_typed_channel_activity_peak_and_digital_silence():
    probe = {"streams": [{"index": 5, "codec_type": "audio", "channels": 2}]}
    media = RecordingMedia(probe, {5: pcm(np.full(4, 0.5), np.zeros(4))})

    result = measure(probe, {}, media)

    track = result["tracks"][0]
    loud, silent = track["channel_measurements"]
    assert track["track_index"] == 0
    assert track["stream_index"] == 5
    assert loud["channel_index"] == 0
    assert loud["active_percent"] == 100.0
    assert loud["peak_dbfs"] == pytest.approx(-6.0206, abs=0.0001)
    assert loud["digital_silence"] is False
    assert silent == {
        "channel_index": 1, "active_percent": 0.0, "digital_silence": True,
    }
    assert track["peak_dbfs"] == pytest.approx(loud["peak_dbfs"])


def test_measure_preserves_audio_track_order_and_stream_indices():
    probe = {"streams": [
        {"index": 0, "codec_type": "video"},
        {"index": 3, "codec_type": "audio", "channels": 1},
        {"index": 8, "codec_type": "audio", "channels": 1},
    ]}
    media = RecordingMedia(probe, {3: pcm(np.full(2, 0.25)), 8: pcm(np.zeros(2))})

    result = measure(probe, {"threshold": "-60dB", "window": "1s"}, media)

    assert [(track["track_index"], track["stream_index"]) for track in result["tracks"]] == [
        (0, 3), (1, 8),
    ]
    assert media.reads == [3, 8]
    assert "peak_dbfs" in result["tracks"][0]
    assert "peak_dbfs" not in result["tracks"][1]


def test_measure_without_audio_does_not_decode():
    probe = {"streams": [{"index": 4, "codec_type": "video", "width": 10}]}
    media = RecordingMedia(probe)

    assert measure(probe, {}, media) == {"tracks": []}
    assert media.reads == []


def test_measure_propagates_stop_and_decode_errors_unchanged():
    probe = {"streams": [{"index": 2, "codec_type": "audio", "channels": 1}]}
    for error in (JobStopped("stopped"), MediaDecodeError("decode failed")):
        media = RecordingMedia(probe, error=error)
        with pytest.raises(type(error)) as raised:
            measure(probe, {}, media)
        assert raised.value is error


def test_measure_rejects_empty_or_incomplete_pcm():
    probe = {"streams": [{"index": 2, "codec_type": "audio", "channels": 1}]}
    for samples, expected in ((b"", "keine Samples"), (b"\x00", "unvollständige PCM-Frames")):
        media = RecordingMedia(probe, {2: samples})
        with pytest.raises(ValueError, match=expected):
            measure(probe, {}, media)


@pytest.mark.parametrize(("channels", "window"), ((1, "61s"), (2, "60s")))
def test_measure_rejects_oversized_windows_before_decoding(channels, window):
    probe = {"streams": [{"index": 6, "codec_type": "audio", "channels": channels}]}
    media = RecordingMedia(probe, {6: pcm(*(np.zeros(1) for _ in range(channels)))})

    with pytest.raises(ValueError, match=r"^Messfenster zu groß oder ungültig\.$"):
        measure(probe, {"window": window}, media)
    assert media.reads == []


@pytest.mark.parametrize("window", (0, -1, math.inf, "NaN", ""))
def test_measure_rejects_nonpositive_or_nonfinite_windows(window):
    probe = {"streams": [{"index": 6, "codec_type": "audio", "channels": 1}]}
    media = RecordingMedia(probe, {6: pcm(np.zeros(1))})

    with pytest.raises(ValueError, match=r"^Messfenster zu groß oder ungültig\.$"):
        measure(probe, {"window": window}, media)
    assert media.reads == []


@pytest.mark.parametrize("threshold", (0, math.inf, -math.inf, "NaN"))
def test_measure_rejects_nonnegative_or_nonfinite_thresholds(threshold):
    probe = {"streams": [{"index": 6, "codec_type": "audio", "channels": 1}]}
    media = RecordingMedia(probe, {6: pcm(np.zeros(1))})

    with pytest.raises(ValueError):
        measure(probe, {"threshold": threshold}, media)
    assert media.reads == []


def test_measure_allows_sixty_second_window_when_memory_bound_is_met():
    probe = {"streams": [{"index": 6, "codec_type": "audio", "channels": 1}]}
    media = RecordingMedia(probe, {6: pcm(np.full(1, 0.5))})

    result = measure(probe, {"window": "60s"}, media)

    assert result["tracks"][0]["channel_measurements"][0]["active_percent"] == 100.0
    assert media.reads == [6]
