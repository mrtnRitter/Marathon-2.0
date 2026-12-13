"""Parse EBU R128 metadata produced by ffmpeg."""

# IMPORTS
from collections.abc import Callable, Mapping
from dataclasses import dataclass
import math
import re
from typing import Any

from marathon.modules.analyse.media import MediaAccess


# CONFIG
filter_text = "ebur128=peak=true:metadata=1,ametadata=mode=print:file=-"
gate_floor = -70.0
_value = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)"
i_pattern = re.compile(r"lavfi\.r128\.I=" + _value, re.IGNORECASE)
peak_pattern = re.compile(r"lavfi\.r128\.true_peaks_ch(\d+)=" + _value, re.IGNORECASE)
pts_pattern = re.compile(r"pts_time:" + _value, re.IGNORECASE)


# TYPES
@dataclass(frozen=True)
class Loudness:
    """Integrated LUFS and linear true peaks for each channel."""

    integrated: float | None
    true_peaks: tuple[float, ...]


# FUNC

def measure_loudness(
    media: MediaAccess,
    stream: Mapping[str, Any],
    report: Callable[[float], None] | None = None,
) -> Loudness:
    """Read integrated loudness and per-channel linear true peak metadata."""
    index = stream.get("index")
    try:
        channels = int(stream.get("channels") or 0)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Audiostream {index}: Kanalzahl nicht lesbar.") from error
    if channels < 1:
        raise ValueError(f"Audiostream {index}: Kanalzahl nicht lesbar.")
    integrated = None
    peaks: dict[int, float] = {}
    for line in media.read_filter_lines(int(index), filter_text):
        if match := i_pattern.search(line):
            value = float(match.group(1))
            integrated = value if math.isfinite(value) else None
        if match := peak_pattern.search(line):
            channel = int(match.group(1))
            if channel < channels:
                peak = float(match.group(2))
                if math.isfinite(peak):
                    peaks[channel] = max(peaks.get(channel, 0.0), peak)
        if report is not None and (match := pts_pattern.search(line)):
            report(float(match.group(1)))
    if integrated is not None and integrated <= gate_floor:
        integrated = None
    return Loudness(integrated, tuple(peaks.get(channel, 0.0) for channel in range(channels)))
