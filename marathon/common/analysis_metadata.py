"""Validation for structured analysis results stored in asset metadata."""

# IMPORTS
import json
import math
import re


# CONFIG
app_name = "Marathon"
app_version = "2.0.0"
_MAX_DEPTH = 12
_MAX_SIZE_BYTES = 256 * 1024
_KEY_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,63}")
_NONNEGATIVE_INTEGER_FIELDS = {
    "track_index",
    "stream_index",
    "channel_index",
    "width",
    "height",
    "channels",
    "sample_rate_hz",
    "top_px",
    "bottom_px",
    "samples",
    "size_bytes",
    "interlaced_frames",
    "progressive_frames",
    "undetermined_frames",
    "left_channel_index",
    "right_channel_index",
}
_BOOLEAN_FIELDS = {"audible", "digital_silence"}
_NUMERIC_FIELDS = {
    "peak_dbfs",
    "active_percent",
    "bitrate_bps",
    "duration_s",
    "integrated_lufs",
    "true_peak_dbtp",
    "avg_frame_rate_fps",
    "r_frame_rate_fps",
    "similarity",
    "time_s",
    "dynamic_active_percent",
    "median_dynamics_db",
    "high_band_share_db",
    "correlation",
    "sampled_duration_s",
}


# FUNC
def _validate_value(value: object, depth: int, active_ids: set[int]) -> None:
    if depth > _MAX_DEPTH:
        raise ValueError
    if type(value) is dict:
        value_id = id(value)
        if value_id in active_ids:
            raise ValueError
        active_ids.add(value_id)
        try:
            for key, item in value.items():
                if type(key) is not str or _KEY_PATTERN.fullmatch(key) is None:
                    raise ValueError
                if key in _NONNEGATIVE_INTEGER_FIELDS and (type(item) is not int or item < 0):
                    raise ValueError
                if key == "mtime_ns" and type(item) is not int:
                    raise ValueError
                if key in _BOOLEAN_FIELDS and type(item) is not bool:
                    raise ValueError
                if key in _NUMERIC_FIELDS and (
                    type(item) not in (int, float) or type(item) is float and not math.isfinite(item)
                ):
                    raise ValueError
                _validate_value(item, depth + 1, active_ids)
        finally:
            active_ids.remove(value_id)
        return

    if type(value) is list:
        value_id = id(value)
        if value_id in active_ids:
            raise ValueError
        active_ids.add(value_id)
        try:
            for item in value:
                _validate_value(item, depth + 1, active_ids)
        finally:
            active_ids.remove(value_id)
        return

    if type(value) is str and "\x00" in value:
        raise ValueError
    if type(value) is float and not math.isfinite(value):
        raise ValueError
    if type(value) not in (str, bool, int, float):
        raise ValueError


def validate_analysis_metadata(value: object) -> None:
    """Validate the JSON structure and size of an analysis metadata value."""
    try:
        if type(value) is not dict:
            raise ValueError
        _validate_value(value, 1, set())
        compact_json = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(compact_json.encode("utf-8")) > _MAX_SIZE_BYTES:
            raise ValueError
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as error:
        raise ValueError("Ungültiger Analysebefund") from error
