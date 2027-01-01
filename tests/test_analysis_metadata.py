"""Tests for the reserved analysis metadata structure."""

# IMPORTS
import copy
import math

import pytest

from marathon.common.analysis_metadata import validate_analysis_metadata


# FUNC
@pytest.mark.parametrize(
    "value",
    [
        {"audio": {"tracks": [{"track_index": 1, "peak_dbfs": -58.2, "audible": False}]}},
        {"enabled": False, "count": 0},
        {},
        {"tracks": []},
    ],
)
def test_accepts_json_analysis_objects(value):
    validate_analysis_metadata(value)


def test_validation_does_not_change_input():
    value = {"audio": {"tracks": [{"track_index": 1, "audible": False}]}}
    original = copy.deepcopy(value)

    validate_analysis_metadata(value)

    assert value == original


@pytest.mark.parametrize(
    "value",
    [
        [],
        None,
        {"result": None},
        {"result": (1, 2)},
        {"result": {1: "bad key"}},
        {"track-index": 1},
        {"Upper": 1},
        {"a": math.nan},
        {"a": math.inf},
        {"a": -math.inf},
    ],
)
def test_rejects_non_json_values_and_invalid_keys(value):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata(value)


def test_accepts_exact_depth_limit():
    value = {}
    for _ in range(11):
        value = {"a": value}

    validate_analysis_metadata(value)


def test_rejects_depth_over_limit():
    value = {}
    for _ in range(12):
        value = {"a": value}

    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata(value)


def test_accepts_scalar_at_depth_12():
    value = 0
    for _ in range(11):
        value = {"a": value}

    validate_analysis_metadata(value)


def test_rejects_scalar_at_depth_13():
    value = 0
    for _ in range(12):
        value = {"a": value}

    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata(value)


def test_rejects_nul_in_text_value():
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {"label": "bad\x00text"}})


def test_accepts_exact_compact_utf8_size_limit():
    value = {"a": "x" * (256 * 1024 - len('{"a":""}'))}

    validate_analysis_metadata(value)


def test_rejects_compact_utf8_size_over_limit():
    value = {"a": "x" * (256 * 1024 - len('{"a":""}') + 1)}

    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata(value)


def test_counts_utf8_bytes_for_size_limit():
    value = {"a": "é" * ((256 * 1024 - len('{"a":""}')) // 2 + 1)}

    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata(value)


def test_rejects_cyclic_input():
    value = {}
    value["self"] = value

    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata(value)


@pytest.mark.parametrize("field", ["track_index", "stream_index", "channel_index"])
def test_accepts_nonnegative_integer_indices(field):
    validate_analysis_metadata({"audio": {"tracks": [{field: 0}]}})


@pytest.mark.parametrize("field", ["track_index", "stream_index", "channel_index"])
def test_rejects_boolean_indices(field):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {"tracks": [{field: True}]}})


@pytest.mark.parametrize("field", ["track_index", "stream_index", "channel_index"])
def test_rejects_negative_indices(field):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {"tracks": [{field: -1}]}})


@pytest.mark.parametrize("field", ["track_index", "stream_index", "channel_index"])
def test_rejects_float_indices(field):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {"tracks": [{field: 1.0}]}})


@pytest.mark.parametrize("field", ["audible", "digital_silence"])
def test_accepts_boolean_core_fields(field):
    validate_analysis_metadata({"audio": {field: False}})


@pytest.mark.parametrize("field", ["audible", "digital_silence"])
def test_rejects_integer_boolean_fields(field):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {field: 1}})


_NUMERIC_FIELDS = [
    "peak_dbfs",
    "active_percent",
    "bitrate_bps",
    "duration_s",
    "integrated_lufs",
    "true_peak_dbtp",
]


@pytest.mark.parametrize("field", _NUMERIC_FIELDS)
def test_accepts_finite_numeric_core_fields(field):
    validate_analysis_metadata({"audio": {field: -12.5}})


@pytest.mark.parametrize("field", _NUMERIC_FIELDS)
def test_rejects_string_numeric_core_fields(field):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {field: "-12"}})


@pytest.mark.parametrize("field", _NUMERIC_FIELDS)
def test_rejects_boolean_numeric_core_fields(field):
    with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
        validate_analysis_metadata({"audio": {field: True}})


def test_allows_missing_optional_core_fields_and_unknown_json_fields():
    validate_analysis_metadata({"audio": {"tracks": [{}], "new_measurement": {"confidence": "high"}}})


_NONNEGATIVE_INTEGER_FIELDS = [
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
]


_ADDITIONAL_NUMERIC_FIELDS = [
    "avg_frame_rate_fps",
    "r_frame_rate_fps",
    "similarity",
    "time_s",
    "dynamic_active_percent",
    "median_dynamics_db",
    "high_band_share_db",
    "correlation",
    "sampled_duration_s",
]


@pytest.mark.parametrize("field", _NONNEGATIVE_INTEGER_FIELDS)
def test_accepts_nonnegative_integer_measurement_fields(field):
    validate_analysis_metadata({"measurement": {field: 0}})


@pytest.mark.parametrize("field", _NONNEGATIVE_INTEGER_FIELDS)
def test_rejects_invalid_nonnegative_integer_measurement_fields(field):
    for value in (True, -1, 1.0, "1"):
        with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
            validate_analysis_metadata({"measurement": {field: value}})


def test_accepts_negative_mtime_ns():
    validate_analysis_metadata({"measurement": {"mtime_ns": -1}})


def test_rejects_non_integer_mtime_ns():
    for value in (True, 1.0, "1"):
        with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
            validate_analysis_metadata({"measurement": {"mtime_ns": value}})


@pytest.mark.parametrize("field", _ADDITIONAL_NUMERIC_FIELDS)
def test_accepts_finite_additional_numeric_fields(field):
    validate_analysis_metadata({"measurement": {field: -1.5}})


@pytest.mark.parametrize("field", _ADDITIONAL_NUMERIC_FIELDS)
def test_rejects_non_numeric_additional_fields(field):
    for value in (True, "1", math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError, match="^Ungültiger Analysebefund$"):
            validate_analysis_metadata({"measurement": {field: value}})
