"""Tests for per-stream sound_quality analysis checks."""

# IMPORTS
import math

import numpy as np
import pytest

from marathon.modules.analyse.sound_quality import check


# FUNC
class FakeMedia:
    def __init__(self, probe, pcm_by_stream, filter_lines):
        self.probe = probe
        self.duration = 4.0
        self.pcm_by_stream = pcm_by_stream
        self.filter_lines = filter_lines
        self.progress = []

    def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
        data = self.pcm_by_stream[stream_index]
        return (data[offset:offset + 32768] for offset in range(0, len(data), 32768))

    def read_filter_lines(self, stream_index, audio_filter):
        assert audio_filter == "ebur128=peak=true:metadata=1,ametadata=mode=print:file=-"
        yield from self.filter_lines[stream_index]

    def report_progress(self, fraction):
        self.progress.append(fraction)


def _probe(channels=1):
    return {"streams": [{"index": 3, "codec_type": "audio", "channels": channels, "sample_rate": "48000"}]}


def _high_tone(frames=192000):
    index = np.arange(frames)
    envelope = np.where((index // 4800) % 2, 0.8, 0.1)
    return envelope * np.sin(2 * math.pi * 5000 * index / 48000)


def _profile(**overrides):
    profile = {"threshold": "-30dB", "min_dynamics": "6dB", "window": "2s", "min_high": "-20dB",
               "max_loudness": "-22.5LUFS", "max_true_peak": "-1dBTP"}
    return profile | overrides


def _lines(integrated, peak):
    return ["frame:0 pts_time:0.5", f"lavfi.r128.I={integrated}", f"lavfi.r128.true_peaks_ch0={peak}"]


# TESTS
def test_dull_signal_fails_the_high_band_criterion():
    index = np.arange(192000)
    envelope = np.where((index // 4800) % 2, 0.8, 0.1)
    dull = envelope * np.sin(2 * math.pi * 100 * index / 48000)
    probe = _probe()
    media = FakeMedia(probe, {3: dull.astype("<f4").tobytes()}, {3: _lines(-25, 0.5)})
    result = check(probe, _profile(), media)
    assert any(failure["criterion"] == "dull" and failure["stream"] == 3 and failure["channel"] == 1
               for failure in result.failures)


def test_loudness_and_true_peak_fail_above_limits_and_pass_below_limits():
    probe = _probe()
    pcm = _high_tone().astype("<f4").tobytes()
    too_loud = FakeMedia(probe, {3: pcm}, {3: _lines(-20, 1.2)})
    failed = check(probe, _profile(), too_loud)
    assert {failure["criterion"] for failure in failed.failures} == {"loudness", "true_peak"}
    quiet = FakeMedia(probe, {3: pcm}, {3: _lines(-25, 0.8)})
    passed = check(probe, _profile(), quiet)
    assert not passed.failures
    assert "Lautheit=-25.0 LUFS" in passed.info[0]


def test_unmeasurable_integrated_loudness_is_info_not_failure():
    probe = _probe()
    pcm = _high_tone().astype("<f4").tobytes()
    media = FakeMedia(probe, {3: pcm}, {3: _lines(-70, 0.5)})
    result = check(probe, _profile(), media)
    assert not any(failure["criterion"] == "loudness" for failure in result.failures)
    assert any("Lautheit=nicht messbar" in line for line in result.info)


@pytest.mark.parametrize(("key", "value"), [("max_loudness", "-22.5Lufs"), ("max_true_peak", "-1DBTP")])
def test_quality_units_are_parsed_case_insensitively(key, value):
    profile = _profile(**{key: value})
    result = check({"streams": []}, profile, FakeMedia({"streams": []}, {}, {}))
    assert result.failures[0]["criterion"] == "stream"


@pytest.mark.parametrize(("key", "value"), [("max_loudness", "loud"), ("max_true_peak", "peak")])
def test_invalid_quality_units_report_the_profile_entry(key, value):
    profile = _profile(**{key: value})
    with pytest.raises(ValueError, match=key):
        check({"streams": []}, profile, FakeMedia({"streams": []}, {}, {}))
