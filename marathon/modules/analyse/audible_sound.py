"""Check the share of audio windows containing audible, dynamic sound."""

# IMPORTS
from collections.abc import Mapping
from typing import Any

import numpy as np

from marathon.modules.analyse._spectrum import analyse_stream, frame_seconds
from marathon.modules.analyse.digital_silence import _db_pattern, _parse, _percent_pattern, _seconds_pattern
from marathon.modules.analyse.media import MediaAccess
from marathon.modules.analyse.plan import CheckResult


# FUNC

def check(probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess) -> CheckResult:
    """Require each audio channel to meet the active-window share and dynamics limits."""
    threshold_db = _parse(profile, "threshold", profile.get("threshold"), _db_pattern)
    min_dynamics = _parse(profile, "min_dynamics", profile.get("min_dynamics"), _db_pattern)
    min_active = _parse(profile, "min_active", profile.get("min_active"), _percent_pattern)
    window = _parse(profile, "window", profile.get("window", 2), _seconds_pattern)
    if threshold_db >= 0:
        raise ValueError("threshold muss kleiner als 0 dB sein.")
    if min_dynamics <= 0:
        raise ValueError("min_dynamics muss größer als 0 dB sein.")
    if not 0 < min_active <= 100:
        raise ValueError("min_active muss größer als 0 und höchstens 100 % sein.")
    if window < 2 * frame_seconds:
        raise ValueError("window muss mindestens 0.2 s sein.")
    streams = [row for row in probe.get("streams", ())
               if isinstance(row, Mapping) and row.get("codec_type") == "audio"]
    if not streams:
        return CheckResult(failures=({"criterion": "stream", "expected": "audio", "actual": "keiner"},))
    floor_db = threshold_db - 20
    threshold_power = 10 ** (threshold_db / 10)
    failures: list[Mapping[str, Any]] = []
    info: list[str] = []
    for stream in streams:
        index = stream.get("index")
        analysis = analyse_stream(media, stream, window, floor_db)
        active = (analysis.mean_square >= threshold_power) & (analysis.dynamics >= min_dynamics)
        total_samples = analysis.samples
        shares = (analysis.window_samples[:, None] * active).sum(axis=0) / total_samples * 100
        failures.extend(
            {"criterion": "min_active", "expected": f"≥ {min_active:g}%", "actual": f"{share:.2f}%",
             "stream": index, "channel": channel}
            for channel, share in enumerate(shares.tolist(), 1) if share < min_active
        )
        channel_info = []
        for channel, share in enumerate(shares, 1):
            values = analysis.dynamics[active[:, channel - 1], channel - 1]
            dynamics_text = f"{float(np.median(values)):.1f} dB" if values.size else "-"
            channel_info.append(f"Kanal {channel} Ton={share:.2f}% Dynamik={dynamics_text}")
        info.append(f"Stream {index} Ist-Werte: " + ", ".join(channel_info))
    return CheckResult(failures=tuple(failures), info=tuple(info))
