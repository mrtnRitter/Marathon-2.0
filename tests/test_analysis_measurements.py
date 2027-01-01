"""Tests for joining measurements from one analysis run."""

# IMPORTS
import copy

import pytest

from marathon.modules.analyse.measurements import merge_measurements


# FUNC
def test_merges_stream_level_and_channel_measurements_for_one_track():
    result = {}
    merge_measurements(result, "audio", {
        "tracks": [{"track_index": 0, "stream_index": 5, "codec": "pcm", "channels": 2}],
    })
    merge_measurements(result, "audio", {
        "tracks": [{
            "track_index": 0,
            "stream_index": 5,
            "peak_dbfs": -6.0,
            "channel_measurements": [
                {"channel_index": 0, "peak_dbfs": -6.0},
                {"channel_index": 1, "peak_dbfs": -9.0},
            ],
        }],
    })
    merge_measurements(result, "audio", {
        "tracks": [{
            "track_index": 0,
            "stream_index": 5,
            "channel_measurements": [
                {"channel_index": 1, "active_percent": 75.0},
                {"channel_index": 0, "active_percent": 100.0},
            ],
        }],
    })

    assert result["audio"]["tracks"] == [{
        "track_index": 0,
        "stream_index": 5,
        "codec": "pcm",
        "channels": 2,
        "peak_dbfs": -6.0,
        "channel_measurements": [
            {"channel_index": 0, "peak_dbfs": -6.0, "active_percent": 100.0},
            {"channel_index": 1, "peak_dbfs": -9.0, "active_percent": 75.0},
        ],
    }]


def test_empty_track_lists_do_not_create_or_clear_tracks():
    result = {}
    merge_measurements(result, "audio", {"tracks": []})
    assert result["audio"]["tracks"] == []

    merge_measurements(result, "audio", {
        "tracks": [{"track_index": 1, "codec": "aac"}],
        "sample_rate_hz": 48000,
    })
    merge_measurements(result, "audio", {"tracks": [], "measured": True})

    assert result["audio"] == {
        "tracks": [{"track_index": 1, "codec": "aac"}],
        "sample_rate_hz": 48000,
        "measured": True,
    }


def test_tracks_and_channels_are_sorted_by_zero_based_index():
    result = {}
    merge_measurements(result, "video", {
        "tracks": [
            {"track_index": 3, "channel_measurements": [{"channel_index": 2}, {"channel_index": 0}]},
            {"track_index": 0, "channel_measurements": [{"channel_index": 1}, {"channel_index": 0}]},
        ],
    })

    tracks = result["video"]["tracks"]
    assert [track["track_index"] for track in tracks] == [0, 3]
    assert [[channel["channel_index"] for channel in track["channel_measurements"]]
            for track in tracks] == [[0, 1], [0, 2]]


def test_newer_measurement_fields_override_older_fields():
    result = {}
    merge_measurements(result, "audio", {
        "status": "first",
        "tracks": [{"track_index": 0, "peak_dbfs": -8.0,
                    "channel_measurements": [{"channel_index": 0, "active_percent": 10.0}]}],
    })
    merge_measurements(result, "audio", {
        "status": "latest",
        "tracks": [{"track_index": 0, "peak_dbfs": -3.0,
                    "channel_measurements": [{"channel_index": 0, "active_percent": 90.0}]}],
    })

    track = result["audio"]["tracks"][0]
    assert result["audio"]["status"] == "latest"
    assert track["peak_dbfs"] == -3.0
    assert track["channel_measurements"] == [{"channel_index": 0, "active_percent": 90.0}]


def test_conflicting_explicit_stream_indices_are_rejected():
    result = {}
    merge_measurements(result, "audio", {"tracks": [{"track_index": 0, "stream_index": 2}]})

    with pytest.raises(ValueError, match="stream_index"):
        merge_measurements(result, "audio", {"tracks": [{"track_index": 0, "stream_index": 7}]})


def test_input_measurements_are_not_mutated_or_retained_by_reference():
    first = {"nested": {"setting": [1]}, "tracks": [
        {"track_index": 0, "channel_measurements": [{"channel_index": 0, "values": [2]}]},
    ]}
    second = {"tracks": [
        {"track_index": 0, "channel_measurements": [{"channel_index": 0, "later": [3]}]},
    ]}
    snapshots = copy.deepcopy((first, second))
    result = {}

    merge_measurements(result, "audio", first)
    merge_measurements(result, "audio", second)
    assert first == snapshots[0]
    assert second == snapshots[1]

    first["nested"]["setting"].append(4)
    second["tracks"][0]["channel_measurements"][0]["later"].append(5)
    assert result["audio"]["nested"] == {"setting": [1]}
    assert result["audio"]["tracks"][0]["channel_measurements"] == [
        {"channel_index": 0, "values": [2], "later": [3]},
    ]
