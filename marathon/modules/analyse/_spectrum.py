"""Windowed spectral analysis shared by dynamic-sound analysis checks."""

# IMPORTS
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from marathon.modules.analyse.media import MediaAccess


# CONFIG
sample_rate = 48_000
frame_seconds = 0.1
low_cut = 100.0
band_edges = tuple(500 * 2 ** (index - 0.5) for index in range(6))
high_bands = 2
sample_bytes = 4


# TYPES
@dataclass(frozen=True)
class Analysis:
    """Per-window power, spectral dynamics, band content, and per-channel peak."""

    window_samples: np.ndarray
    mean_square: np.ndarray
    dynamics: np.ndarray
    content: np.ndarray
    peak: np.ndarray

    @property
    def samples(self) -> int:
        """Return decoded samples per channel."""
        return int(self.window_samples.sum())


# FUNC

def _window_stats(values: np.ndarray, floor_db: float) -> tuple[np.ndarray, np.ndarray]:
    frame_size = round(frame_seconds * sample_rate)
    frame_count = len(values) // frame_size
    channels = values.shape[1]
    if not frame_count:
        return np.zeros(channels), np.zeros((channels, len(band_edges) - 1))
    frames = values[:frame_count * frame_size].reshape(frame_count, frame_size, channels)
    hann = np.hanning(frame_size)
    spectrum = np.fft.rfft(frames * hann[None, :, None], axis=1)
    power = np.abs(spectrum) ** 2 * (2 / (frame_size * np.sum(hann ** 2)))
    frequencies = np.fft.rfftfreq(frame_size, 1 / sample_rate)
    bands = [power[:, frequencies >= low_cut, :].sum(axis=1)]
    bands.extend(power[:, (frequencies >= lower) & (frequencies < upper), :].sum(axis=1)
                 for lower, upper in zip(band_edges, band_edges[1:]))
    band_power = np.stack(bands, axis=1)
    levels = 10 * np.log10(np.maximum(band_power, 10 ** (floor_db / 10)))
    dynamics = (np.percentile(levels, 90, axis=0) - np.percentile(levels, 10, axis=0)).max(axis=0)
    content = np.percentile(band_power[:, 1:, :], 90, axis=0) - np.percentile(band_power[:, 1:, :], 10, axis=0)
    return dynamics, content.T


def _analyse_window(data: bytes, channels: int, floor_db: float) -> tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    values = np.frombuffer(data, dtype="<f4").reshape(-1, channels).astype(np.float64)
    clean = np.nan_to_num(values, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
    mean_square = np.mean(np.square(clean), axis=0)
    peak = np.max(np.abs(clean), axis=0)
    dynamics, content = _window_stats(clean, floor_db)
    return len(clean), mean_square, dynamics, content, peak


def analyse_stream(media: MediaAccess, stream: Mapping[str, Any], window: float, floor_db: float) -> Analysis:
    """Decode and analyse each configured window, retaining only window summaries."""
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
    frames_per_window = max(1, round(window / frame_seconds))
    window_frames = round(frame_seconds * sample_rate) * frames_per_window
    frame_bytes = channels * sample_bytes
    window_bytes = window_frames * frame_bytes
    pending = bytearray()
    window_samples: list[int] = []
    mean_square: list[np.ndarray] = []
    dynamics: list[np.ndarray] = []
    content: list[np.ndarray] = []
    peak = np.zeros(channels, dtype=np.float64)

    def add_window(data: bytes) -> None:
        count, rms_power, window_dynamics, window_content, window_peak = _analyse_window(data, channels, floor_db)
        window_samples.append(count)
        mean_square.append(rms_power)
        dynamics.append(window_dynamics)
        content.append(window_content)
        np.maximum(peak, window_peak, out=peak)

    for chunk in media.read_pcm(stream_index, sample_rate=sample_rate):
        pending.extend(chunk)
        while len(pending) >= window_bytes:
            add_window(bytes(pending[:window_bytes]))
            del pending[:window_bytes]
    if pending:
        if len(pending) % frame_bytes:
            raise ValueError(f"Audiostream {index}: unvollständige PCM-Frames.")
        add_window(bytes(pending))
    if not window_samples:
        raise ValueError(f"Audiostream {index}: keine Samples dekodierbar.")
    return Analysis(
        np.asarray(window_samples, dtype=np.int64), np.stack(mean_square), np.stack(dynamics),
        np.stack(content), peak,
    )
