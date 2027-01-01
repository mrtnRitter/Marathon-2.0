"""Measure sampled field classifications for each video stream."""

# IMPORTS
from collections.abc import Iterator, Mapping
from typing import Any

from marathon.modules.analyse.media import MediaAccess


# CONFIG
app_name = "Marathon"
app_version = "2.0.0"
_default_max_frames = 250
_max_frames = 250


# FUNC
def _video_streams(probe: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return video streams in probe order."""
    streams = probe.get("streams", ())
    if not isinstance(streams, (list, tuple)):
        return []
    return [
        stream for stream in streams
        if isinstance(stream, Mapping) and stream.get("codec_type") == "video"
    ]


def _stream_index(stream: Mapping[str, Any]) -> int:
    value = stream.get("index")
    if isinstance(value, bool):
        raise ValueError("Videostreamindex nicht lesbar.")
    try:
        index = int(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("Videostreamindex nicht lesbar.") from error
    if index < 0:
        raise ValueError("Videostreamindex nicht lesbar.")
    return index


def _close_lines(lines: Iterator[str]) -> None:
    close = getattr(lines, "close", None)
    if callable(close):
        close()


def _field_scan(lines: Iterator[str], max_frames: int) -> dict[str, int]:
    """Count at most max_frames recognized idet rows while draining the decoder."""
    counts = {"interlaced_frames": 0, "progressive_frames": 0, "undetermined_frames": 0}
    classifications = {
        "tff": "interlaced_frames",
        "bff": "interlaced_frames",
        "progressive": "progressive_frames",
        "undetermined": "undetermined_frames",
    }
    samples = 0
    try:
        for line in lines:
            key, separator, value = line.partition("=")
            if not separator or key.strip() != "lavfi.idet.multiple.current_frame":
                continue
            count_key = classifications.get(value.strip())
            if count_key is not None and samples < max_frames:
                counts[count_key] += 1
                samples += 1
    finally:
        _close_lines(lines)
    if not samples:
        return {"samples": 0}
    return {**counts, "samples": samples}


def measure(probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess) -> dict[str, Any]:
    """Measure per-track idet samples independently of the reported field order."""
    max_frames = profile.get("max_frames", _default_max_frames)
    if type(max_frames) is not int or not 1 <= max_frames <= _max_frames:
        raise ValueError("max_frames muss eine ganze Zahl von 1 bis 250 sein.")
    tracks: list[dict[str, Any]] = []
    for track_index, stream in enumerate(_video_streams(probe)):
        stream_index = _stream_index(stream)
        lines = media.read_idet_lines(stream_index, max_frames=max_frames)
        tracks.append({
            "track_index": track_index,
            "stream_index": stream_index,
            "field_scan": _field_scan(lines, max_frames),
        })
    return {"tracks": tracks}
