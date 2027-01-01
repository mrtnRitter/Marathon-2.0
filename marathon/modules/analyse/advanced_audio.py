"""Structured audible-sound, sound-quality, and channel-correlation measurements."""

# IMPORTS
from collections.abc import Iterator, Mapping
import math
from typing import Any

import numpy as np

from marathon.modules.analyse._loudness import measure_loudness
from marathon.modules.analyse._spectrum import Analysis, analyse_stream, high_bands
from marathon.modules.analyse.digital_silence import _db_pattern, _parse, _seconds_pattern
from marathon.modules.analyse.media import MediaAccess


# CONFIG
spectrum_sample_rate = 48_000
channel_sample_rate = 8_000
spectrum_sample_limit_s = 30.0
channel_sample_limit_s = 10.0
channel_limit = 8
sample_bytes = 4


# FUNC
def _audio_streams(probe: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [stream for stream in probe.get("streams", ())
            if isinstance(stream, Mapping) and stream.get("codec_type") == "audio"]


def _stream_details(stream: Mapping[str, Any]) -> tuple[int, int]:
    index = stream.get("index")
    try:
        stream_index = int(index)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Audiostream {index}: Index nicht lesbar.") from error
    try:
        channels = int(stream.get("channels") or 0)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Audiostream {index}: Kanalzahl nicht lesbar.") from error
    if channels < 1:
        raise ValueError(f"Audiostream {index}: Kanalzahl nicht lesbar.")
    return stream_index, channels


def _analysis_settings(profile: Mapping[str, Any]) -> tuple[float, float, float]:
    threshold_db = _parse(profile, "threshold", profile.get("threshold", "-60dB"), _db_pattern)
    min_dynamics = _parse(profile, "min_dynamics", profile.get("min_dynamics", "6dB"), _db_pattern)
    window = _parse(profile, "window", profile.get("window", "2s"), _seconds_pattern)
    if threshold_db >= 0:
        raise ValueError("threshold muss kleiner als 0 dB sein.")
    if min_dynamics <= 0:
        raise ValueError("min_dynamics muss größer als 0 dB sein.")
    if not 0.2 <= window <= 10:
        raise ValueError("window muss zwischen 0.2 s und 10 s liegen.")
    return threshold_db, min_dynamics, window


class _LimitedPCMAccess:
    """Expose only a bounded prefix of one stream while retaining the source's stop behavior."""

    def __init__(self, media: MediaAccess, stream_index: int, channels: int, limit_s: float) -> None:
        self._media = media
        self._stream_index = stream_index
        self._channels = channels
        self._limit_s = limit_s
        self._reader: Iterator[bytes] | None = None
        self.sampled_duration_s = 0.0

    def read_pcm(self, stream_index: int, sample_rate: int = 48_000) -> Iterator[bytes]:
        if stream_index != self._stream_index:
            raise ValueError(f"Audiostream {stream_index} passt nicht zum PCM-Adapter.")
        if self._reader is not None:
            raise RuntimeError("Der PCM-Adapter liest bereits einen Audiostream.")
        reader = self._bounded_pcm(stream_index, sample_rate)
        self._reader = reader
        return reader

    def _bounded_pcm(self, stream_index: int, sample_rate: int) -> Iterator[bytes]:
        if sample_rate < 1 or self._channels < 1:
            raise ValueError("Samplerate und Kanalzahl müssen positiv sein.")
        source = iter(self._media.read_pcm(stream_index, sample_rate=sample_rate))
        frame_bytes = self._channels * sample_bytes
        limit_frames = round(self._limit_s * sample_rate)
        total_frames = 0
        pending = bytearray()
        try:
            for chunk in source:
                pending.extend(chunk)
                complete_bytes = len(pending) // frame_bytes * frame_bytes
                remaining_bytes = (limit_frames - total_frames) * frame_bytes
                emitted_bytes = min(complete_bytes, remaining_bytes)
                if emitted_bytes:
                    total_frames += emitted_bytes // frame_bytes
                    self.sampled_duration_s = total_frames / sample_rate
                    yield bytes(pending[:emitted_bytes])
                if total_frames >= limit_frames:
                    return
                if complete_bytes:
                    del pending[:complete_bytes]
            if pending:
                yield bytes(pending)
        finally:
            close = getattr(source, "close", None)
            if close is not None:
                close()
            self._reader = None

    def close(self) -> None:
        """Close an active bounded reader and its underlying media generator."""
        reader = self._reader
        if reader is not None:
            reader.close()


def _limited_analysis(
    media: MediaAccess,
    stream_index: int,
    channels: int,
    window: float,
    threshold_db: float,
) -> tuple[Analysis, float]:
    """Reuse the spectrum analysis through a read_pcm adapter capped at 30 seconds."""
    adapter = _LimitedPCMAccess(media, stream_index, channels, spectrum_sample_limit_s)
    try:
        analysis = analyse_stream(adapter, {"index": stream_index, "channels": channels}, window, threshold_db - 20)
    finally:
        adapter.close()
    return analysis, adapter.sampled_duration_s


def _active_windows(analysis: Analysis, threshold_db: float, min_dynamics: float) -> np.ndarray:
    threshold_power = 10 ** (threshold_db / 10)
    return (analysis.mean_square >= threshold_power) & (analysis.dynamics >= min_dynamics)


def measure_audible_sound(
    probe: Mapping[str, Any],
    profile: Mapping[str, Any],
    media: MediaAccess,
) -> dict[str, Any]:
    """Measure dynamic activity by audio track and channel without assigning a verdict."""
    threshold_db, min_dynamics, window = _analysis_settings(profile)
    streams = _audio_streams(probe)
    if not streams:
        return {"tracks": []}
    tracks: list[dict[str, Any]] = []
    for track_index, stream in enumerate(streams):
        stream_index, channels = _stream_details(stream)
        analysis, sampled_duration_s = _limited_analysis(
            media, stream_index, channels, window, threshold_db,
        )
        active = _active_windows(analysis, threshold_db, min_dynamics)
        channel_measurements: list[dict[str, Any]] = []
        for channel_index in range(channels):
            channel_active = active[:, channel_index]
            dynamic_active_percent = float(
                (analysis.window_samples[channel_active].sum() / analysis.samples) * 100
            )
            channel: dict[str, Any] = {
                "channel_index": channel_index,
                "audible": bool(channel_active.any()),
                "dynamic_active_percent": dynamic_active_percent,
            }
            if channel_active.any():
                channel["median_dynamics_db"] = float(
                    np.median(analysis.dynamics[channel_active, channel_index])
                )
            channel_measurements.append(channel)
        tracks.append({
            "track_index": track_index,
            "stream_index": stream_index,
            "sampled_duration_s": sampled_duration_s,
            "audible": any(channel["audible"] for channel in channel_measurements),
            "channel_measurements": channel_measurements,
        })
    return {"tracks": tracks}


def measure_sound_quality(
    probe: Mapping[str, Any],
    profile: Mapping[str, Any],
    media: MediaAccess,
) -> dict[str, Any]:
    """Measure available loudness, true-peak, and high-band values without QC limits."""
    threshold_db, min_dynamics, window = _analysis_settings(profile)
    streams = _audio_streams(probe)
    if not streams:
        return {"tracks": []}
    tracks: list[dict[str, Any]] = []
    for track_index, stream in enumerate(streams):
        stream_index, channels = _stream_details(stream)
        analysis, sampled_duration_s = _limited_analysis(
            media, stream_index, channels, window, threshold_db,
        )
        active = _active_windows(analysis, threshold_db, min_dynamics)
        loudness = measure_loudness(media, stream)
        track: dict[str, Any] = {
            "track_index": track_index,
            "stream_index": stream_index,
            "sampled_duration_s": sampled_duration_s,
            "channel_measurements": [],
        }
        if loudness.integrated is not None and math.isfinite(loudness.integrated):
            track["integrated_lufs"] = loudness.integrated
        channel_measurements: list[dict[str, Any]] = []
        for channel_index in range(channels):
            channel: dict[str, Any] = {"channel_index": channel_index}
            if channel_index < len(loudness.true_peaks):
                peak = loudness.true_peaks[channel_index]
                if math.isfinite(peak) and peak > 0:
                    channel["true_peak_dbtp"] = 20 * math.log10(peak)
            content = analysis.content[active[:, channel_index], channel_index]
            if content.size:
                total_energy = float(content.sum())
                high_energy = float(content[:, -high_bands:].sum())
                if math.isfinite(total_energy) and math.isfinite(high_energy) and total_energy > 0 and high_energy > 0:
                    channel["high_band_share_db"] = 10 * math.log10(high_energy / total_energy)
            channel_measurements.append(channel)
        track["channel_measurements"] = channel_measurements
        tracks.append(track)
    return {"tracks": tracks}


def measure_channel_compare(
    probe: Mapping[str, Any],
    profile: Mapping[str, Any],
    media: MediaAccess,
) -> dict[str, Any]:
    """Measure signed centered correlations between non-constant audio channels."""
    streams = _audio_streams(probe)
    if not streams:
        return {"tracks": []}
    tracks: list[dict[str, Any]] = []
    for track_index, stream in enumerate(streams):
        stream_index, channels = _stream_details(stream)
        adapter = _LimitedPCMAccess(media, stream_index, channels, channel_sample_limit_s)
        chunks: list[np.ndarray] = []
        try:
            for chunk in adapter.read_pcm(stream_index, sample_rate=channel_sample_rate):
                values = np.frombuffer(chunk, dtype="<f4").reshape(-1, channels)
                clean = np.nan_to_num(values[:, :channel_limit].astype(np.float64), copy=False,
                                      nan=0.0, posinf=0.0, neginf=0.0)
                if clean.size:
                    chunks.append(clean)
        finally:
            adapter.close()
        if not chunks:
            raise ValueError(f"Audiostream {stream_index}: keine Samples dekodierbar.")
        values = np.concatenate(chunks, axis=0)
        channel_count = min(channels, channel_limit)
        channel_pairs: list[dict[str, Any]] = []
        centered: list[np.ndarray | None] = []
        norms: list[float] = []
        for channel_index in range(channel_count):
            channel = values[:, channel_index]
            centered_channel = channel - np.mean(channel)
            norm = float(np.linalg.norm(centered_channel))
            centered.append(centered_channel if norm > 0 and math.isfinite(norm) else None)
            norms.append(norm)
        for left_index in range(channel_count):
            for right_index in range(left_index + 1, channel_count):
                left = centered[left_index]
                right = centered[right_index]
                denominator = norms[left_index] * norms[right_index]
                if left is None or right is None or denominator <= 0:
                    continue
                correlation = float(np.dot(left, right) / denominator)
                if math.isfinite(correlation):
                    channel_pairs.append({
                        "left_channel_index": left_index,
                        "right_channel_index": right_index,
                        "correlation": correlation,
                    })
        tracks.append({
            "track_index": track_index,
            "stream_index": stream_index,
            "sampled_duration_s": adapter.sampled_duration_s,
            "channel_pairs": channel_pairs,
        })
    return {"tracks": tracks}
