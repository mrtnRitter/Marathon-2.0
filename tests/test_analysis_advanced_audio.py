"""Contract tests for bounded audio measurements without pass/fail criteria."""

# IMPORTS
import math

import numpy as np
import pytest

from marathon.modules.analyse.advanced_audio import (
    measure_audible_sound,
    measure_channel_compare,
    measure_sound_quality,
)


# FUNC
class FakeMedia:
    def __init__(self, probe, pcm_by_stream=None, filter_lines=None):
        self.probe = probe
        self.pcm_by_stream = pcm_by_stream or {}
        self.filter_lines = filter_lines or {}
        self.read_calls = []
        self.filter_calls = []
        self.closed_streams = []

    def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
        self.read_calls.append((stream_index, sample_rate))
        data = self.pcm_by_stream[stream_index]

        def chunks():
            try:
                for offset in range(0, len(data), 32 * 1024):
                    yield data[offset:offset + 32 * 1024]
            finally:
                self.closed_streams.append(stream_index)

        return chunks()

    def read_filter_lines(self, stream_index, filter_text):
        self.filter_calls.append((stream_index, filter_text))
        yield from self.filter_lines.get(stream_index, ())


def pcm(*channels):
    return np.stack(channels, axis=1).astype("<f4").tobytes()


def tone(amplitude, frequency=440, frames=4800, rate=48000):
    return amplitude * np.sin(2 * math.pi * frequency * np.arange(frames) / rate)


# TESTS
def test_all_measurements_return_empty_tracks_without_audio_or_decode():
    probe = {"streams": [{"index": 0, "codec_type": "video"}]}
    media = FakeMedia(probe)

    assert measure_audible_sound(probe, {}, media) == {"tracks": []}
    assert measure_sound_quality(probe, {}, media) == {"tracks": []}
    assert measure_channel_compare(probe, {}, media) == {"tracks": []}
    assert media.read_calls == []
    assert media.filter_calls == []


def test_audible_measurement_is_structured_bounded_and_closes_pcm(monkeypatch):
    from marathon.modules.analyse import audible_sound, digital_silence, sound_quality

    monkeypatch.setattr(audible_sound, "check", lambda *args: pytest.fail("check() must not be called"))
    monkeypatch.setattr(digital_silence, "check", lambda *args: pytest.fail("check() must not be called"))
    monkeypatch.setattr(sound_quality, "check", lambda *args: pytest.fail("check() must not be called"))
    probe = {"streams": [{"index": 5, "codec_type": "audio", "channels": 1}]}
    high = pcm(tone(0.5))
    low = pcm(tone(0.05))
    class LongMedia(FakeMedia):
        def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
            self.read_calls.append((stream_index, sample_rate))

            def chunks():
                try:
                    for index in range(300):
                        yield high if index % 2 == 0 else low
                finally:
                    self.closed_streams.append(stream_index)

            return chunks()

    media = LongMedia(probe)
    result = measure_audible_sound(probe, {}, media)

    track = result["tracks"][0]
    assert (track["track_index"], track["stream_index"]) == (0, 5)
    assert track["sampled_duration_s"] == pytest.approx(30.0)
    assert track["audible"] is True
    channel = track["channel_measurements"][0]
    assert channel["channel_index"] == 0
    assert channel["audible"] is True
    assert channel["dynamic_active_percent"] == pytest.approx(100.0)
    assert channel["median_dynamics_db"] >= 6.0
    assert media.read_calls == [(5, 48000)]
    assert media.closed_streams == [5]


def test_sound_quality_reports_only_measurable_values(monkeypatch):
    from marathon.modules.analyse import digital_silence, sound_quality

    monkeypatch.setattr(digital_silence, "check", lambda *args: pytest.fail("check() must not be called"))
    monkeypatch.setattr(sound_quality, "check", lambda *args: pytest.fail("check() must not be called"))
    probe = {"streams": [
        {"index": 2, "codec_type": "audio", "channels": 2},
        {"index": 3, "codec_type": "audio", "channels": 1},
    ]}
    active = np.concatenate([tone(0.5, 6000), tone(0.05, 6000)] * 10)
    silent = np.zeros_like(active)
    media = FakeMedia(
        probe,
        {2: pcm(active, silent), 3: pcm(np.zeros_like(active))},
        {2: [
            "lavfi.r128.I=-18.0",
            "lavfi.r128.true_peaks_ch0=0.5",
            "lavfi.r128.true_peaks_ch1=0",
        ]},
    )

    track, silent_track = measure_sound_quality(probe, {}, media)["tracks"]

    assert track["integrated_lufs"] == pytest.approx(-18.0)
    assert track["sampled_duration_s"] == pytest.approx(2.0)
    first, second = track["channel_measurements"]
    assert first["true_peak_dbtp"] == pytest.approx(20 * math.log10(0.5))
    assert first["high_band_share_db"] is not None
    assert "true_peak_dbtp" not in second
    assert "high_band_share_db" not in second
    assert "integrated_lufs" not in silent_track
    assert silent_track["channel_measurements"] == [{"channel_index": 0}]
    assert media.read_calls == [(2, 48000), (3, 48000)]
    assert media.closed_streams == [2, 3]
    assert [call[0] for call in media.filter_calls] == [2, 3]


def test_channel_compare_preserves_signed_correlations_and_omits_constant_channels():
    rate = 8000
    signal = np.sin(2 * math.pi * 311 * np.arange(rate) / rate).astype(np.float32)
    probe = {"streams": [{"index": 7, "codec_type": "audio", "channels": 5}]}
    media = FakeMedia(probe, {7: pcm(signal, signal, -signal, np.zeros(rate), np.full(rate, 0.25))})

    track = measure_channel_compare(probe, {}, media)["tracks"][0]
    pairs = {(row["left_channel_index"], row["right_channel_index"]): row["correlation"]
             for row in track["channel_pairs"]}

    assert track["sampled_duration_s"] == pytest.approx(1.0)
    assert pairs[(0, 1)] == pytest.approx(1.0)
    assert pairs[(0, 2)] == pytest.approx(-1.0)
    assert pairs[(1, 2)] == pytest.approx(-1.0)
    assert all(left < 3 and right < 3 for left, right in pairs)
    assert media.read_calls == [(7, 8000)]
    assert media.closed_streams == [7]


def test_channel_compare_stops_after_ten_seconds_and_uses_at_most_eight_channels():
    rate = 8000
    one_second = pcm(*(tone(0.5, 311, rate, rate).astype(np.float32) for _ in range(9)))
    probe = {"streams": [{"index": 8, "codec_type": "audio", "channels": 9}]}

    class LongMedia(FakeMedia):
        def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
            self.read_calls.append((stream_index, sample_rate))

            def chunks():
                try:
                    for _ in range(12):
                        yield one_second
                finally:
                    self.closed_streams.append(stream_index)

            return chunks()

    media = LongMedia(probe)
    track = measure_channel_compare(probe, {}, media)["tracks"][0]

    assert track["sampled_duration_s"] == pytest.approx(10.0)
    assert all(row["left_channel_index"] < 8 and row["right_channel_index"] < 8
               for row in track["channel_pairs"])
    assert len(track["channel_pairs"]) == 28
    assert media.closed_streams == [8]


# Extra bounded-reader contract tests
def test_audio_tracks_keep_probe_order_and_stream_indices():
    probe = {"streams": [
        {"index": 0, "codec_type": "video"},
        {"index": 8, "codec_type": "audio", "channels": 1},
        {"index": 2, "codec_type": "audio", "channels": 1},
    ]}
    media = FakeMedia(probe, {8: pcm(tone(0.5, frames=9600)), 2: pcm(np.zeros(9600))})

    tracks = measure_audible_sound(probe, {}, media)["tracks"]

    assert [(track["track_index"], track["stream_index"]) for track in tracks] == [(0, 8), (1, 2)]
    assert media.read_calls == [(8, 48000), (2, 48000)]
    assert media.closed_streams == [8, 2]


def test_pcm_reader_closes_when_decode_fails():
    probe = {"streams": [{"index": 9, "codec_type": "audio", "channels": 1}]}

    class BrokenMedia(FakeMedia):
        def read_pcm(self, stream_index, sample_rate=48000, chunk_s=1.0):
            self.read_calls.append((stream_index, sample_rate))

            def chunks():
                try:
                    yield pcm(tone(0.5))
                    raise RuntimeError("controlled decode stop")
                finally:
                    self.closed_streams.append(stream_index)

            return chunks()

    media = BrokenMedia(probe)

    with pytest.raises(RuntimeError, match="controlled decode stop"):
        measure_audible_sound(probe, {}, media)
    assert media.closed_streams == [9]
