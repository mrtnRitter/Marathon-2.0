"""Check media stream properties against an analysis profile."""

# IMPORTS
from collections.abc import Mapping
from fractions import Fraction
from math import isfinite
from pathlib import Path
import re
import subprocess
import time
from typing import Any

from marathon.modules._job import RetryableError, check_stop
from marathon.modules.analyse.media import MediaAccess
from marathon.modules.analyse.plan import CheckResult


# CONFIG
_stream_types = {"video": "v", "audio": "a"}
_interlaced_orders = {"tt", "bb", "tb", "bt"}
_number_pattern = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([kKmM]?)\s*$")
probe_timeout_s = 60.0


# FUNC
def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if number == number and abs(number) != float("inf") else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        if "/" in text:
            fraction = Fraction(text)
            return float(fraction)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    match = _number_pattern.fullmatch(text)
    if match is None:
        return None
    number = float(match.group(1))
    if number != number or abs(number) == float("inf"):
        return None
    suffix = match.group(2).casefold()
    return number * {"": 1, "k": 1_000, "m": 1_000_000}[suffix]


def _profile_error(profile: Mapping[str, Any], key: str, value: Any, expected: str) -> ValueError:
    name = profile.get("name") or profile.get("profile")
    prefix = f"Profil {name}: " if isinstance(name, str) and name else ""
    return ValueError(f"{prefix}{key}: ungültiger Wert {value!r}; erwartet {expected}.")


def _parse_expected(profile: Mapping[str, Any], key: str, value: Any) -> Any:
    if isinstance(value, list):
        if not value:
            raise _profile_error(profile, key, value, "mindestens einen Wert")
        return [_parse_expected(profile, key, item) for item in value]
    if isinstance(value, Mapping):
        if not value or set(value) - {"min", "max"}:
            raise _profile_error(profile, key, value, "min und/oder max")
        bounds = {bound: _number(item) for bound, item in value.items()}
        if any(item is None for item in bounds.values()):
            raise _profile_error(profile, key, value, "numerische Grenzen")
        return bounds
    if key in {"width", "height", "channels", "sample_rate", "bitrate", "fps"}:
        parsed = _number(value)
        if parsed is None:
            raise _profile_error(profile, key, value, "eine Zahl")
        return parsed
    if not isinstance(value, (str, int, float, bool)):
        raise _profile_error(profile, key, value, "einen einfachen Wert")
    return value


def _actual(stream: Mapping[str, Any], key: str, probe: Mapping[str, Any], measured: Mapping[int, float] | None) -> Any:
    if key == "codec":
        return stream.get("codec_name")
    if key == "scan":
        order = stream.get("field_order")
        return "progressive" if order == "progressive" else "interlaced" if order in _interlaced_orders else None
    if key == "fps":
        return _number(stream.get("r_frame_rate"))
    if key == "bitrate":
        if measured is not None:
            try:
                return measured.get(int(stream.get("index")))
            except (TypeError, ValueError, OverflowError):
                return None
        stream_rate = _number(stream.get("bit_rate"))
        format_data = probe.get("format")
        return stream_rate if stream_rate is not None else (
            _number(format_data.get("bit_rate")) if isinstance(format_data, Mapping) else None
        )
    return stream.get(key)


def _matches(actual: Any, expected: Any, key: str) -> bool:
    if actual is None:
        return False
    if isinstance(expected, list):
        return any(_matches(actual, item, key) for item in expected)
    if isinstance(expected, Mapping):
        number = _number(actual)
        return number is not None and all(
            number >= expected["min"] if bound == "min" else number <= expected["max"]
            for bound in expected
        )
    actual_number, expected_number = _number(actual), _number(expected)
    if actual_number is not None and expected_number is not None:
        precision = 3 if key == "fps" else 9
        return round(actual_number, precision) == round(expected_number, precision)
    return str(actual).casefold() == str(expected).casefold()


def _show(value: Any, key: str = "") -> str:
    if value is None:
        return "-"
    if key == "bitrate" and (number := _number(value)) is not None:
        for suffix, factor in (("M", 1_000_000), ("k", 1_000)):
            if abs(number) >= factor:
                return f"{number / factor:.4g}{suffix}"
        return f"{number:g}"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _show_expected(value: Any) -> str:
    def show(item: Any) -> str:
        return f"{item:g}" if isinstance(item, float) else str(item)

    if isinstance(value, list):
        return " | ".join(map(show, value))
    if isinstance(value, Mapping):
        low, high = value.get("min"), value.get("max")
        if low is not None and high is not None:
            return f"{show(low)} bis {show(high)}"
        return f">= {show(low)}" if low is not None else f"<= {show(high)}"
    return show(value)


def _probe_executable(media: Any) -> Path:
    tools_dir = Path(media.ffmpeg_dir)
    for directory in (tools_dir, tools_dir / "bin"):
        for name in ("ffprobe.exe", "ffprobe"):
            executable = directory / name
            if executable.is_file():
                return executable
    raise ValueError("ffprobe fehlt für die gemessene Bitrate.")


def _kill_probe_process(process: subprocess.Popen[bytes]) -> None:
    try:
        process.kill()
    except Exception:
        pass
    try:
        process.wait(timeout=5)
    except Exception:
        try:
            process.terminate()
        except Exception:
            pass
        try:
            process.wait(timeout=5)
        except Exception:
            pass


def _stop_probe_process(process: subprocess.Popen[bytes]) -> None:
    try:
        if process.poll() is not None:
            return
    except Exception:
        pass
    try:
        process.terminate()
    except Exception:
        pass
    try:
        process.wait(timeout=5)
        return
    except Exception:
        _kill_probe_process(process)


def _check_media_stop(media: Any) -> None:
    job = getattr(media, "job", None)
    stop = getattr(job, "stop", None)
    if stop is not None:
        check_stop(stop)


def _measure_bitrates(streams: list[Mapping[str, Any]], media: MediaAccess, stream_type: str) -> dict[int, float]:
    command = [
        str(_probe_executable(media)), "-v", "error", "-select_streams", _stream_types[stream_type],
        "-show_entries", "packet=stream_index,size", "-of", "compact=p=0:nk=0", str(media.file),
    ]
    _check_media_stop(media)
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as error:
        raise ValueError(f"Bitrate-Messung mit ffprobe fehlgeschlagen: {error}") from error
    deadline = time.monotonic() + probe_timeout_s
    timed_out = False
    try:
        while True:
            _check_media_stop(media)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                _kill_probe_process(process)
                raise RetryableError("ffprobe antwortet nicht")
            try:
                stdout, stderr = process.communicate(timeout=min(0.5, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
            raise ValueError(f"Bitrate-Messung mit ffprobe fehlgeschlagen: {detail[-1] if detail else 'ohne Meldung'}")
    finally:
        if not timed_out:
            _stop_probe_process(process)
        for pipe in (process.stdout, process.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
    sizes: dict[int, int] = {}
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        entry = dict(part.split("=", 1) for part in line.split("|") if "=" in part)
        try:
            index, size = int(entry["stream_index"]), int(entry["size"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if size > 0:
            sizes[index] = sizes.get(index, 0) + size
    duration = media.duration
    result: dict[int, float] = {}
    for stream in streams:
        try:
            index = int(stream.get("index"))
        except (TypeError, ValueError, OverflowError):
            continue
        try:
            stream_duration = float(stream.get("duration"))
        except (TypeError, ValueError, OverflowError):
            stream_duration = duration
        seconds = stream_duration if stream_duration is not None and isfinite(stream_duration) and stream_duration > 0 else duration
        byte_count = sizes.get(index, 0)
        if byte_count > 0 and seconds is not None and isfinite(seconds) and seconds > 0:
            result[index] = byte_count * 8 / seconds
    return result


def _measurement_number(value: Any) -> float | None:
    try:
        return _number(value)
    except OverflowError:
        return None


def _measurement_integer(value: Any) -> int | None:
    number = _measurement_number(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _measurement_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def measure(probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess) -> dict[str, Any]:
    """Project reported properties for each stream of the configured type."""
    stream_type = profile.get("stream")
    if not isinstance(stream_type, str) or stream_type not in _stream_types:
        raise _profile_error(profile, "stream", stream_type, "video oder audio")
    source = profile.get("bitrate_source", "file")
    if not isinstance(source, str) or source not in {"file", "measured"}:
        raise _profile_error(profile, "bitrate_source", source, "file oder measured")
    probe_streams = probe.get("streams", ())
    streams = [stream for stream in probe_streams if isinstance(stream, Mapping)
               and stream.get("codec_type") == stream_type] if isinstance(probe_streams, (list, tuple)) else []
    if not streams:
        return {"tracks": []}
    measured = _measure_bitrates(streams, media, stream_type) if source == "measured" else None
    tracks: list[dict[str, Any]] = []
    for track_index, stream in enumerate(streams):
        track: dict[str, Any] = {"track_index": track_index}
        stream_index = _measurement_integer(stream.get("index"))
        if stream_index is not None:
            track["stream_index"] = stream_index
        if source == "measured":
            bitrate = _measurement_number(measured.get(stream_index)) if stream_index is not None else None
        else:
            bitrate = _measurement_number(stream.get("bit_rate"))
        if bitrate is not None:
            track["bitrate_bps"] = int(bitrate) if bitrate.is_integer() else bitrate
        for output_key, source_key in (("codec", "codec_name"), ("channel_layout", "channel_layout"),
                                       ("field_order", "field_order"), ("pixel_format", "pix_fmt")):
            value = _measurement_text(stream.get(source_key))
            if value is not None and (output_key != "channel_layout" or stream_type == "audio") \
                    and (output_key not in {"field_order", "pixel_format"} or stream_type == "video"):
                track[output_key] = value
        duration = _measurement_number(stream.get("duration"))
        if duration is not None:
            track["duration_s"] = duration
        numeric_fields = {"width": "width", "height": "height", "channels": "channels",
                          "sample_rate_hz": "sample_rate"}
        for output_key, source_key in numeric_fields.items():
            if output_key in {"width", "height"} and stream_type != "video":
                continue
            if output_key in {"channels", "sample_rate_hz"} and stream_type != "audio":
                continue
            value = _measurement_integer(stream.get(source_key))
            if value is not None:
                track[output_key] = value
        if stream_type == "video":
            for output_key, source_key in (("avg_frame_rate_fps", "avg_frame_rate"),
                                           ("r_frame_rate_fps", "r_frame_rate")):
                value = _measurement_number(stream.get(source_key))
                if value is not None:
                    track[output_key] = value
            field_order = track.get("field_order")
            if isinstance(field_order, str):
                normalized_order = field_order.casefold()
                if normalized_order == "progressive":
                    track["scan"] = "progressive"
                elif normalized_order in _interlaced_orders:
                    track["scan"] = "interlaced"
        tracks.append(track)
    return {"tracks": tracks}


def check(probe: Mapping[str, Any], profile: Mapping[str, Any], media: MediaAccess) -> CheckResult:
    """Check every stream of the configured type and return its failures and measurements."""
    stream_type = profile.get("stream")
    if not isinstance(stream_type, str) or stream_type not in _stream_types:
        raise _profile_error(profile, "stream", stream_type, "video oder audio")
    source = profile.get("bitrate_source", "file")
    if not isinstance(source, str) or source not in {"file", "measured"}:
        raise _profile_error(profile, "bitrate_source", source, "file oder measured")
    criteria = [(key, value, _parse_expected(profile, key, value)) for key, value in profile.items()
                if key not in {"tool", "name", "profile", "stream", "bitrate_source"}]
    if not criteria:
        raise ValueError("Keine stream_specs-Kriterien angegeben.")
    streams = [stream for stream in probe.get("streams", ())
               if isinstance(stream, Mapping) and stream.get("codec_type") == stream_type]
    if not streams:
        return CheckResult(failures=({"criterion": "stream", "expected": stream_type, "actual": "keiner"},))
    measured = None
    if source == "measured" and any(key == "bitrate" for key, _, _ in criteria):
        measured = _measure_bitrates(streams, media, stream_type)
    source_label = "Messung" if measured is not None else "Datei"
    info = [f"{len(streams)} {stream_type}-Stream(s) geprüft" +
            (f", Bitrate aus {source_label}" if any(key == "bitrate" for key, _, _ in criteria) else "")]
    failures: list[Mapping[str, Any]] = []
    for stream in streams:
        index = stream.get("index")
        values = {key: _actual(stream, key, probe, measured) for key, _, _ in criteria}
        missed = []
        for key, expected_display, expected in criteria:
            actual = values[key]
            if not _matches(actual, expected, key):
                missed.append({"criterion": key, "expected": _show_expected(expected_display), "actual": _show(actual, key), "stream": index})
        failures.extend(missed)
        if missed:
            info.append(f"Stream {index} Ist-Werte: " + ", ".join(f"{key}={_show(value, key)}" for key, value in values.items()))
    return CheckResult(failures=tuple(failures), info=tuple(info))
