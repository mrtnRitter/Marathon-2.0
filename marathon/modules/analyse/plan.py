"""Profiles, check planning, and report helpers for analysis."""

# IMPORTS
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
import tomllib
from typing import Any


# CONFIG
profiles_dir = Path(__file__).with_name("profiles")
profile_tools = {"stream_specs", "digital_silence", "audible_sound", "sound_quality"}


# TYPES
@dataclass(frozen=True)
class CheckResult:
    """Raw check outcome returned by an analysis tool."""

    failures: tuple[Mapping[str, Any], ...] = ()
    info: tuple[str, ...] = ()


# FUNC
def profile_names() -> list[str]:
    """Return available analysis profile names in alphabetical order."""
    return sorted(path.stem for path in profiles_dir.glob("*.toml") if path.is_file())


def load_profile(name: str) -> dict[str, Any]:
    """Load a profile and validate its tool-specific required and allowed fields."""
    prefix = f"Profil {name}: "
    if not isinstance(name, str) or Path(name).name != name:
        raise ValueError(prefix + "Datei unbekannt")
    path = profiles_dir / f"{name}.toml"
    if not path.is_file():
        raise ValueError(prefix + "Datei unbekannt")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError(prefix + f"Datei ungültig: {error}") from error
    tool = data.get("tool")
    if not isinstance(tool, str) or tool not in profile_tools:
        raise ValueError(prefix + f"Prüftool unbekannt: {tool}")
    if tool == "stream_specs":
        required = {"tool", "stream"}
        allowed = {
            "tool", "stream", "bitrate_source", "codec", "codec_name", "width", "height", "scan", "field_order",
            "fps", "avg_frame_rate", "r_frame_rate", "bitrate", "sample_rate", "channels", "channel_layout",
        }
    elif tool == "digital_silence":
        required = {"tool", "threshold", "min_active"}
        allowed = {"tool", "threshold", "min_active", "window"}
    elif tool == "audible_sound":
        required = {"tool", "threshold", "min_dynamics", "min_active", "window"}
        allowed = required
    else:
        required = {
            "tool", "threshold", "min_dynamics", "window", "min_high", "max_loudness", "max_true_peak",
        }
        allowed = required
    unknown = set(data) - allowed
    if unknown:
        key = sorted(unknown)[0]
        raise ValueError(prefix + f"Eintrag unbekannt: {key}")
    missing = required - set(data)
    if missing:
        key = sorted(missing)[0]
        raise ValueError(prefix + f"Pflichtwert fehlt: {key}")
    if tool == "stream_specs":
        if not isinstance(data["stream"], str) or data["stream"] not in {"video", "audio"}:
            raise ValueError(prefix + "stream muss video oder audio sein")
        source = data.get("bitrate_source", "file")
        if not isinstance(source, str) or source not in {"file", "measured"}:
            raise ValueError(prefix + "bitrate_source muss file oder measured sein")
        if not set(data) - {"tool", "stream", "bitrate_source"}:
            raise ValueError(prefix + "keine Kriterien angegeben")
    return data


def check_record(tool: str, profile: str, must_fail: bool, result: CheckResult) -> dict[str, Any]:
    """Apply the expected-failure rule and return one report check."""
    failures = tuple(dict(failure) for failure in result.failures)
    info = list(result.info)
    passed = not failures
    if must_fail and passed:
        passed = False
        failures = ({"criterion": "must_fail", "expected": "nicht bestanden", "actual": "bestanden"},)
    elif must_fail and failures:
        info.extend(
            f"erwartet nicht bestanden: {failure.get('criterion', '')} Soll {failure.get('expected', '')} Ist {failure.get('actual', '')}"
            for failure in failures
        )
        failures = ()
        passed = True
    return {
        "tool": tool,
        "profile": profile,
        "must_fail": must_fail,
        "status": "bestanden" if passed else "nicht bestanden",
        "failures": list(failures),
        "info": info,
    }


def failure_log_lines(checks: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]]) -> list[str]:
    """Format report failures as the analysis module's user-facing log lines."""
    return [
        f"Analyse nicht bestanden: {check['tool']}({check['profile']}): {failure.get('criterion', '')} "
        f"Soll {failure.get('expected', '')} Ist {failure.get('actual', '')}"
        for check in checks
        for failure in check.get("failures", ())
    ]


def truncate_log(lines: list[str], limit: int = 20) -> tuple[str, ...]:
    """Limit an analysis log to `limit` lines, reserving the final line for an omitted-count notice."""
    if len(lines) <= limit:
        return tuple(lines)
    kept = max(0, limit - 1)
    omitted = len(lines) - kept
    return (*lines[:kept], f"… und {omitted} weitere")
