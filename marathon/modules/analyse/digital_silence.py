"""Check the active-sound share of every audio stream channel."""

# IMPORTS
from collections.abc import Mapping
import math
import re
from typing import Any

import numpy as np

from marathon.modules.analyse.media import MediaAccess
from marathon.modules.analyse.plan import CheckResult


# CONFIG
sample_rate = 48_000
sample_bytes = 4
_db_pattern = re.compile(r"^\s*(-?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:dbfs|db)?\s*$", re.IGNORECASE)
_percent_pattern = re.compile(r"^\s*(\d+(?:\.\d*)?|\.\d+)\s*%?\s*$")
_seconds_pattern = re.compile(r"^\s*(\d+(?:\.\d*)?|\.\d+)\s*s?\s*$", re.IGNORECASE)


# FUNC
def _parse(profile: Mapping[str, Any], key: str, value: Any, pattern: re.Pattern[str]) -> float:
    if isinstance(value, bool):
        number = None
    elif isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        match = pattern.fullmatch(value)
        number = float(match.group(1)) if match is not None else None
    else:
        number = None
    if number is None or not math.isfinite(number):
        name = profile.get("name") or profile.get("profile")
        prefix = f"Profil {name}: " if isinstance(name, str) and name else ""
        raise ValueError(f"{prefix}{key}: ungültiger Wert {value!r}.")
    return number


def _db_text(value: float) -> str:
    return f"{20 * math.log10(value):.1f} dBFS" if value > 0 else "-inf dBFS"


def _audio_streams(probe: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [stream for stream in probe.get("streams", ())
            if isinstance(stream, Mapping) and stream.get("codec_type") == "audio"]


def _measure_stream(media: MediaAccess, stream: Mapping[str, Any], channels: int, window_frames: int,
                    threshold: float) -> tuple[list[float], list[float]]:
    try:
        index = int(stream.get("index"))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("Audiostream: Index nicht lesbar.") from error
    frame_bytes = channels * sample_bytes
    window_bytes = window_frames * frame_bytes
    pending = bytearray()
    active_frames = np.zeros(channels, dtype=np.int64)
    peak = np.zeros(channels, dtype=np.float64)
    total_frames = 0

    def add_window(data: bytes, frames: int) -> None:
        nonlocal total_frames
        values = np.frombuffer(data, dtype="<f4").reshape(frames, channels)
        values = np.nan_to_num(values, copy=True, nan=0.0, posinf=0.0, neginf=0.0)
        rms = np.sqrt(np.mean(np.square(values.astype(np.float64)), axis=0))
        active_frames[:] += (rms >= threshold) * frames
        peak[:] = np.maximum(peak, np.max(np.abs(values), axis=0))
        total_frames += frames

    for chunk in media.read_pcm(index, sample_rate=sample_rate):
        pending.extend(chunk)
        if len(pending) < window_bytes:
            continue
        complete_bytes = len(pending) // window_bytes * window_bytes
        data = memoryview(pending)[:complete_bytes]
        for offset in range(0, complete_bytes, window_bytes):
            add_window(data[offset:offset + window_bytes], window_frames)
        del data
        del pending[:complete_bytes]
    if pending:
        complete_bytes = len(pending) // frame_bytes * frame_bytes
        if complete_bytes != len(pending):
            raise ValueError(f"Audiostream {index}: unvollständige PCM-Frames.")
        frames = complete_bytes // frame_bytes
        if frames:
            add_window(bytes(pending), frames)
    if not total_frames:
        raise ValueError(f"Audiostream {index}: keine Samples dekodierbar.")
    shares = (active_frames / total_frames * 100).tolist()
    return shares, peak.tolist()


def check(probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess) -> CheckResult:
    """Check that each audio channel has enough windows at or above the RMS threshold."""
    threshold_db = _parse(profile, "threshold", profile.get("threshold"), _db_pattern)
    min_active = _parse(profile, "min_active", profile.get("min_active"), _percent_pattern)
    window = _parse(profile, "window", profile.get("window", 1), _seconds_pattern)
    if threshold_db >= 0:
        raise ValueError("threshold muss kleiner als 0 dB sein.")
    if not 0 < min_active <= 100:
        raise ValueError("min_active muss größer als 0 und höchstens 100 % sein.")
    if window <= 0:
        raise ValueError("window muss größer als 0 sein.")
    streams = _audio_streams(probe)
    if not streams:
        return CheckResult(failures=({"criterion": "stream", "expected": "audio", "actual": "keiner"},))
    level = 10 ** (threshold_db / 20)
    window_frames = max(1, round(window * sample_rate))
    failures: list[Mapping[str, Any]] = []
    info: list[str] = []
    for stream in streams:
        index = stream.get("index")
        try:
            channels = int(stream.get("channels") or 0)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"Audiostream {index}: Kanalzahl nicht lesbar.") from error
        if channels < 1:
            raise ValueError(f"Audiostream {index}: Kanalzahl nicht lesbar.")
        shares, peaks = _measure_stream(media, stream, channels, window_frames, level)
        failures.extend(
            {"criterion": "min_active", "expected": f"≥ {min_active:g}%", "actual": f"{share:.2f}%",
             "stream": index, "channel": channel}
            for channel, share in enumerate(shares, 1) if share < min_active
        )
        info.append(f"Stream {index} Ist-Werte: " + ", ".join(
            f"Kanal {channel} Ton={share:.2f}% Spitze={_db_text(value)}"
            for channel, (share, value) in enumerate(zip(shares, peaks), 1)
        ))
    return CheckResult(failures=tuple(failures), info=tuple(info))
