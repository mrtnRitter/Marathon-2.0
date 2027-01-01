"""Join measurements belonging to one analysis run."""

# IMPORTS
from collections.abc import Mapping
from copy import deepcopy
from typing import Any


# CONFIG
app_name = "Marathon"
app_version = "2.0.0"


# FUNC
def _index(value: Any, field: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"Ungültiger {field}.")
    return value


def _merge_channels(track: dict[str, Any], channels: Any) -> None:
    if not isinstance(channels, (list, tuple)):
        raise ValueError("Ungültige channel_measurements.")
    channel_by_index: dict[int, dict[str, Any]] = {}
    for channel in track.get("channel_measurements", ()):
        if not isinstance(channel, Mapping):
            raise ValueError("Ungültige channel_measurements.")
        channel_index = _index(channel.get("channel_index"), "channel_index")
        channel_by_index[channel_index] = deepcopy(dict(channel))

    for channel in channels:
        if not isinstance(channel, Mapping):
            raise ValueError("Ungültige channel_measurements.")
        channel_index = _index(channel.get("channel_index"), "channel_index")
        current = channel_by_index.setdefault(channel_index, {"channel_index": channel_index})
        current.update({key: deepcopy(value) for key, value in channel.items() if key != "channel_index"})

    track["channel_measurements"] = [channel_by_index[index] for index in sorted(channel_by_index)]


def merge_measurements(result: dict[str, Any], section: str, measurement: Mapping[str, Any]) -> None:
    """Merge one measurement row into its section for the current run."""
    existing_section = result.get(section, {})
    if not isinstance(existing_section, Mapping):
        raise ValueError(f"Ungültiger Abschnitt {section!r}.")
    section_result = deepcopy(dict(existing_section))
    incoming_tracks = measurement.get("tracks", ())
    if not isinstance(incoming_tracks, (list, tuple)):
        raise ValueError("Ungültige tracks.")

    track_by_index: dict[int, dict[str, Any]] = {}
    for track in section_result.get("tracks", ()):
        if not isinstance(track, Mapping):
            raise ValueError("Ungültige tracks.")
        track_index = _index(track.get("track_index"), "track_index")
        track_by_index[track_index] = deepcopy(dict(track))

    for track in incoming_tracks:
        if not isinstance(track, Mapping):
            raise ValueError("Ungültige tracks.")
        track_index = _index(track.get("track_index"), "track_index")
        current = track_by_index.setdefault(track_index, {"track_index": track_index})
        for key, value in track.items():
            if key == "track_index":
                continue
            if key == "stream_index" and value is not None and current.get(key) is not None \
                    and current[key] != value:
                raise ValueError(f"Widersprüchlicher stream_index für track_index {track_index}.")
            if key == "channel_measurements":
                _merge_channels(current, value)
            else:
                current[key] = deepcopy(value)

    for key, value in measurement.items():
        if key != "tracks":
            section_result[key] = deepcopy(value)
    section_result["tracks"] = [track_by_index[index] for index in sorted(track_by_index)]
    result[section] = section_result


# MAIN


# EXEC
