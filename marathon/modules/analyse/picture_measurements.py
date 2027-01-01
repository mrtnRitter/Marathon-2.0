"""Measure black bars and similarity to one configured reference frame."""

# IMPORTS
from collections.abc import Iterator, Mapping
from pathlib import Path, PureWindowsPath
from typing import Any

import numpy as np

from marathon.modules.analyse.media import MediaAccess, MediaDecodeError


# CONFIG
app_name = "Marathon"
app_version = "2.0.0"
_bar_width = 160
_bar_height = 90
_reference_width = 64
_reference_height = 64
_reference_rate = 5


# FUNC
def _video_streams(probe: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return video streams in probe order."""
    streams = probe.get("streams", ())
    if not isinstance(streams, (list, tuple)):
        return []
    return [stream for stream in streams if isinstance(stream, Mapping) and stream.get("codec_type") == "video"]


def _stream_index(stream: Mapping[str, Any]) -> int:
    try:
        value = stream.get("index")
        if isinstance(value, bool):
            raise ValueError
        index = int(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("Videostreamindex nicht lesbar.") from error
    if index < 0:
        raise ValueError("Videostreamindex nicht lesbar.")
    return index


def _reported_height(stream: Mapping[str, Any]) -> int | None:
    value = stream.get("height")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isdecimal():
        height = int(value)
        return height if height > 0 else None
    return None


def _edge_rows(frame: np.ndarray) -> tuple[int, int] | None:
    """Return contiguous dark row counts, excluding a fully dark image."""
    if np.all(frame <= 16):
        return None
    dark_rows = np.count_nonzero(frame <= 16, axis=1) * 100 >= frame.shape[1] * 95
    top = int(np.argmax(~dark_rows)) if np.any(~dark_rows) else frame.shape[0]
    bottom = int(np.argmax(~dark_rows[::-1])) if np.any(~dark_rows) else frame.shape[0]
    return top, bottom


def _close_frames(frames: Iterator[bytes]) -> None:
    close = getattr(frames, "close", None)
    if callable(close):
        close()


def _reference_path(profile: Mapping[str, Any]) -> Path | None:
    directory = profile.get("reference_dir")
    name = profile.get("reference_name")
    if directory is None or name is None or name == "":
        return None
    if (not isinstance(name, str) or name in {".", ".."} or ".." in name
            or "/" in name or "\\" in name or Path(name).is_absolute() or PureWindowsPath(name).is_absolute()):
        raise ValueError("reference_name muss ein einfacher Dateiname sein.")
    try:
        root = Path(directory).resolve()
        reference = (root / name).resolve()
    except (OSError, TypeError, ValueError) as error:
        raise ValueError("reference_dir ist ungültig.") from error
    if not reference.is_relative_to(root):
        raise ValueError("Referenzbild muss im Referenzordner liegen.")
    return reference


def _first_reference_frame(media: MediaAccess, reference_path: Path) -> bytes | None:
    frames = media.read_gray_frames(
        None,
        width=_reference_width,
        height=_reference_height,
        rate=_reference_rate,
        max_frames=1,
        input_path=reference_path,
    )
    first_frame = None
    try:
        for payload in frames:
            if first_frame is None:
                first_frame = payload
        return first_frame
    finally:
        _close_frames(frames)


def measure_black_bars(
    probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess,
) -> dict[str, Any]:
    """Measure the smallest consistent top and bottom black bars per video stream."""
    tracks: list[dict[str, Any]] = []
    for track_index, stream in enumerate(_video_streams(probe)):
        stream_index = _stream_index(stream)
        top_rows: list[int] = []
        bottom_rows: list[int] = []
        frames = media.read_gray_frames(
            stream_index,
            width=_bar_width,
            height=_bar_height,
            rate=1,
            max_frames=30,
        )
        try:
            for payload in frames:
                frame = np.frombuffer(payload, dtype=np.uint8).reshape(_bar_height, _bar_width)
                edges = _edge_rows(frame)
                if edges is not None:
                    top_rows.append(edges[0])
                    bottom_rows.append(edges[1])
        finally:
            _close_frames(frames)

        black_bars: dict[str, int] = {"samples": len(top_rows)}
        source_height = _reported_height(stream)
        if source_height is not None and top_rows:
            top = min(top_rows)
            bottom = min(bottom_rows)
            black_bars.update({
                "top_px": round(top * source_height / _bar_height),
                "bottom_px": round(bottom * source_height / _bar_height),
            })
        tracks.append({
            "track_index": track_index,
            "stream_index": stream_index,
            "black_bars": black_bars,
        })
    return {"tracks": tracks}


def measure_reference_frame(
    probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess,
) -> dict[str, Any]:
    """Measure the closest sampled frame to one reference image."""
    streams = _video_streams(probe)
    if not streams:
        return {"samples": 0}

    scan_seconds = profile.get("scan_seconds", 20)
    if type(scan_seconds) is not int or not 1 <= scan_seconds <= 120:
        raise ValueError("scan_seconds muss eine ganze Zahl von 1 bis 120 sein.")
    reference_path = _reference_path(profile)
    if reference_path is None:
        raise ValueError("Referenzbild muss im Profil konfiguriert sein.")
    if not reference_path.is_file():
        raise ValueError("Referenzbild fehlt oder ist nicht lesbar.")

    reference_payload = _first_reference_frame(media, reference_path)
    if reference_payload is None:
        raise MediaDecodeError("Referenzbild enthält keinen vollständigen Graubild-Frame")
    reference = np.frombuffer(reference_payload, dtype=np.uint8).reshape(_reference_height, _reference_width)

    stream_index = _stream_index(streams[0])
    frames = media.read_gray_frames(
        stream_index,
        width=_reference_width,
        height=_reference_height,
        rate=_reference_rate,
        max_frames=scan_seconds * _reference_rate,
    )
    best_similarity: float | None = None
    best_frame_index = 0
    samples = 0
    try:
        for frame_index, payload in enumerate(frames):
            frame = np.frombuffer(payload, dtype=np.uint8).reshape(_reference_height, _reference_width)
            difference = np.abs(frame.astype(np.int16) - reference.astype(np.int16))
            similarity = 1.0 - float(np.mean(difference)) / 255.0
            if best_similarity is None or similarity > best_similarity:
                best_similarity = similarity
                best_frame_index = frame_index
            samples += 1
    finally:
        _close_frames(frames)

    if best_similarity is None:
        return {"samples": 0}
    return {
        "similarity": best_similarity,
        "time_s": best_frame_index / _reference_rate,
        "samples": samples,
        "stream_index": stream_index,
    }


# MAIN


# EXEC
