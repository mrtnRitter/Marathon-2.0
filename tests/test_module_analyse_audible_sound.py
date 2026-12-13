"""Tests for per-channel audible_sound analysis checks."""

# IMPORTS
import math

import numpy as np

from marathon.modules.analyse.audible_sound import check


# FUNC
class FakeMedia:
    def __init__(self, probe, pcm_by_stream):
        self.probe = probe
        self.duration = 4.5
        self.pcm_by_stream = pcm_by_stream
        self.progress = []

    def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
        data = self.pcm_by_stream[stream_index]
        return (data[offset:offset + 32768] for offset in range(0, len(data), 32768))

    def report_progress(self, fraction):
        self.progress.append(fraction)


def _pcm(*channels):
    return np.stack(channels, axis=1).astype("<f4").tobytes()


def _dynamic_tone(frames=216000, rate=48000):
    index = np.arange(frames)
    envelope = np.where((index // 4800) % 2, 0.8, 0.1)
    return envelope * np.sin(2 * math.pi * 440 * index / rate)


def _check(channels, *, min_active="10%", window="2s"):
    probe = {"streams": [{"index": 2, "codec_type": "audio", "channels": len(channels)}]}
    profile = {"threshold": "-30dB", "min_dynamics": "6dB", "min_active": min_active, "window": window}
    return check(probe, profile, FakeMedia(probe, {2: _pcm(*channels)}))


# TESTS
def test_stationary_sine_noise_and_constant_tone_are_silent():
    frames = 216000
    rate = 48000
    index = np.arange(4800)
    noise_block = np.random.default_rng(14).normal(0, 0.2, 4800)
    signals = [
        0.5 * np.sin(2 * math.pi * 440 * np.arange(frames) / rate),
        np.tile(noise_block, frames // len(noise_block)),
        np.full(frames, 0.25),
    ]
    for signal in signals:
        result = _check([signal])
        assert result.failures
        assert result.failures[0]["criterion"] == "min_active"
        assert result.failures[0]["channel"] == 1


def test_dynamic_sound_counts_only_qualifying_window_share_and_partial_window():
    active = _dynamic_tone(frames=96000)
    partial_silence = np.zeros(24000)
    result = _check([np.concatenate((active, partial_silence))], min_active="90%")
    assert len(result.failures) == 1
    assert result.failures[0]["actual"] == "80.00%"
    assert result.failures[0]["channel"] == 1


def test_multiple_channels_are_checked_independently():
    frames = 216000
    dynamic = _dynamic_tone(frames)
    steady = 0.5 * np.sin(2 * math.pi * 440 * np.arange(frames) / 48000)
    result = _check([dynamic, steady])
    assert [(failure["stream"], failure["channel"]) for failure in result.failures] == [(2, 2)]
    assert "Kanal 1 Ton=" in result.info[0]
    assert "Kanal 2 Ton=" in result.info[0]
