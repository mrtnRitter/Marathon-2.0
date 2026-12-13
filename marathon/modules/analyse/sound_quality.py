"""Check high-frequency content, integrated loudness, and true peak."""

# IMPORTS
from collections.abc import Mapping
import math
import re
from typing import Any


from marathon.modules.analyse._loudness import measure_loudness
from marathon.modules.analyse._spectrum import analyse_stream, high_bands
from marathon.modules.analyse.digital_silence import _db_pattern, _parse, _seconds_pattern
from marathon.modules.analyse.media import MediaAccess
from marathon.modules.analyse.plan import CheckResult


# CONFIG
_number = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)"
lufs_pattern = re.compile(r"^\s*" + _number + r"\s*(?:lufs)?\s*$", re.IGNORECASE)
dbtp_pattern = re.compile(r"^\s*" + _number + r"\s*(?:dbtp|db)?\s*$", re.IGNORECASE)


# FUNC

def check(probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess) -> CheckResult:
    """Check each audio stream's dynamic high-band content, loudness, and true peak."""
    threshold_db = _parse(profile, "threshold", profile.get("threshold"), _db_pattern)
    min_dynamics = _parse(profile, "min_dynamics", profile.get("min_dynamics"), _db_pattern)
    min_high = _parse(profile, "min_high", profile.get("min_high"), _db_pattern)
    max_loudness = _parse(profile, "max_loudness", profile.get("max_loudness"), lufs_pattern)
    max_true_peak = _parse(profile, "max_true_peak", profile.get("max_true_peak"), dbtp_pattern)
    window = _parse(profile, "window", profile.get("window", 2), _seconds_pattern)
    if threshold_db >= 0:
        raise ValueError("threshold muss kleiner als 0 dB sein.")
    if min_dynamics <= 0:
        raise ValueError("min_dynamics muss größer als 0 dB sein.")
    if min_high >= 0:
        raise ValueError("min_high muss kleiner als 0 dB sein.")
    if max_loudness >= 0:
        raise ValueError("max_loudness muss kleiner als 0 LUFS sein.")
    if max_true_peak > 0:
        raise ValueError("max_true_peak darf höchstens 0 dBTP sein.")
    if window < 0.2:
        raise ValueError("window muss mindestens 0.2 s sein.")
    streams = [row for row in probe.get("streams", ())
               if isinstance(row, Mapping) and row.get("codec_type") == "audio"]
    if not streams:
        return CheckResult(failures=({"criterion": "stream", "expected": "audio", "actual": "keiner"},))
    threshold_power = 10 ** (threshold_db / 10)
    failures: list[Mapping[str, Any]] = []
    info: list[str] = []
    for stream in streams:
        index = stream.get("index")
        analysis = analyse_stream(media, stream, window, threshold_db - 20)
        dynamic_sound = (analysis.mean_square >= threshold_power) & (analysis.dynamics >= min_dynamics)
        loudness = measure_loudness(media, stream)
        if loudness.integrated is not None and loudness.integrated > max_loudness:
            failures.append({"criterion": "loudness", "expected": f"≤ {max_loudness:g} LUFS",
                             "actual": f"{loudness.integrated:.1f} LUFS", "stream": index})
        channel_info = []
        for channel in range(analysis.mean_square.shape[1]):
            content = analysis.content[dynamic_sound[:, channel], channel]
            content_total = float(content.sum())
            high_share = None if content_total <= 0 else float(content[:, -high_bands:].sum() / content_total)
            high_db = -math.inf if high_share == 0 else (10 * math.log10(high_share) if high_share is not None else None)
            if high_db is not None and high_db < min_high:
                failures.append({"criterion": "dull", "expected": f"≥ {min_high:g} dB Höhenanteil ab 2.8 kHz",
                                 "actual": f"{high_db:.1f} dB", "stream": index, "channel": channel + 1})
            peak = loudness.true_peaks[channel]
            peak_db = 20 * math.log10(peak) if peak > 0 else -math.inf
            if peak_db > max_true_peak:
                failures.append({"criterion": "true_peak", "expected": f"≤ {max_true_peak:g} dBTP",
                                 "actual": f"{peak_db:.1f} dBTP", "stream": index, "channel": channel + 1})
            high_text = "kein Ton" if high_db is None else f"{high_db:.1f} dB"
            peak_text = f"{peak_db:.1f} dBTP" if math.isfinite(peak_db) else "-inf dBTP"
            channel_info.append(f"Kanal {channel + 1} Höhen={high_text} Spitze={peak_text}")
        loudness_text = "nicht messbar" if loudness.integrated is None else f"{loudness.integrated:.1f} LUFS"
        info.append(f"Stream {index} Ist-Werte: Lautheit={loudness_text}, " + ", ".join(channel_info))
    return CheckResult(failures=tuple(failures), info=tuple(info))
