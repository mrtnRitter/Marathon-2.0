"""Analysis module that measures media assets and stores structured findings."""

# IMPORTS
from collections.abc import Callable, Mapping
from importlib import import_module
import math
from pathlib import Path, PureWindowsPath
import re
from typing import Any

from marathon.modules._job import ModuleJob, ModuleResult
from marathon.modules.analyse.measurement_run import run_measurements


# CONFIG
_tool_modules = {
    "stream_specs": "marathon.modules.analyse.stream_specs",
    "digital_silence": "marathon.modules.analyse.digital_silence",
    "audible_sound": "marathon.modules.analyse.advanced_audio",
    "sound_quality": "marathon.modules.analyse.advanced_audio",
    "channel_compare": "marathon.modules.analyse.advanced_audio",
    "black_bars": "marathon.modules.analyse.picture_measurements",
    "field_scan": "marathon.modules.analyse.field_scan",
    "reference_frame": "marathon.modules.analyse.picture_measurements",
}
_measurement_functions = {
    "stream_specs": "measure",
    "digital_silence": "measure",
    "audible_sound": "measure_audible_sound",
    "sound_quality": "measure_sound_quality",
    "channel_compare": "measure_channel_compare",
    "black_bars": "measure_black_bars",
    "field_scan": "measure",
    "reference_frame": "measure_reference_frame",
}
_measurement_sections = {
    "digital_silence": "audio",
    "audible_sound": "audio",
    "sound_quality": "audio",
    "channel_compare": "audio",
    "black_bars": "video",
    "field_scan": "video",
    "reference_frame": "reference_frame",
}
_TOOL_NAMES = tuple(_tool_modules)
_PLAN_ID = re.compile(r"[a-z0-9_]{1,40}\Z")
_INTEGER_PROFILE_FIELDS = {"max_frames", "scan_seconds"}
default_plan = [{"id": "r_video", "tool": "stream_specs", "profile": None}]
defaults = {"plan": default_plan}


MODULE = {
    "execution": "worker",
    "id": "analyse",
    "name": "Analyse",
    "category": "Medien",
    "icon": "shield-check",
    "description": "Misst die Datei des Assets nach dem Messplan des Presets.",
    "has_input": True,
    "outputs": [
        {"id": "measured", "label": "Gemessen", "description": "Strukturierte Messungen abgeschlossen"},
        {"id": "error", "label": "Fehler", "description": "Messung nach allen Versuchen nicht möglich"},
    ],
    "settings": [
        {
            "key": "plan", "label": "Messplan", "type": "rows", "row_id": True,
            "add_label": "Messung hinzufügen", "default": default_plan,
            "help": "Alle Messungen laufen nacheinander und liefern strukturierte Messwerte.",
            "columns": [
                {"key": "tool", "label": "Messart", "type": "select", "options": list(_TOOL_NAMES)},
                {"key": "profile", "label": "Profil", "type": "profile", "profile_kind_from": "tool"},
            ],
        },
    ],
    "sort_order": 75,
    "profiles": [
        {"kind": "stream_specs", "label": "Stream-Eigenschaften", "fields": [
            {"key": "stream", "label": "Stream", "type": "select", "options": ["video", "audio"], "required": True},
            {"key": "bitrate_source", "label": "Bitrate-Quelle", "type": "select", "options": ["file", "measured"], "default": "file"},
        ]},
        {"kind": "digital_silence", "label": "Digitale Stille", "fields": [
            {"key": "threshold", "label": "Schwelle", "type": "text", "default": "-60dB", "required": True},
            {"key": "window", "label": "Fenster", "type": "text", "default": "1s"},
        ]},
        {"kind": "audible_sound", "label": "Hörbarer Ton", "fields": [
            {"key": "threshold", "label": "Schwelle", "type": "text", "default": "-60dB", "required": True},
            {"key": "min_dynamics", "label": "Mindestdynamik", "type": "text", "default": "6dB", "required": True},
            {"key": "window", "label": "Fenster", "type": "text", "default": "2s", "required": True},
        ]},
        {"kind": "sound_quality", "label": "Tonqualität", "fields": [
            {"key": "threshold", "label": "Schwelle", "type": "text", "default": "-60dB", "required": True},
            {"key": "min_dynamics", "label": "Mindestdynamik", "type": "text", "default": "6dB", "required": True},
            {"key": "window", "label": "Fenster", "type": "text", "default": "2s", "required": True},
        ]},
        {"kind": "channel_compare", "label": "Kanalvergleich", "fields": []},
        {"kind": "black_bars", "label": "Schwarzränder", "fields": []},
        {"kind": "field_scan", "label": "Feldabtastung", "fields": [
            {"key": "max_frames", "label": "Maximale Bilder", "type": "number", "default": 250,
             "required": True, "min": 1, "max": 250},
        ]},
        {"kind": "reference_frame", "label": "Referenzbild", "fields": [
            {"key": "reference_dir", "label": "Referenzordner", "type": "text", "required": True},
            {"key": "reference_name", "label": "Referenzdatei", "type": "text", "required": True},
            {"key": "scan_seconds", "label": "Suchdauer", "type": "number", "default": 20,
             "required": True, "min": 1, "max": 120},
        ]},
    ],
}


# FUNC
def _valid_profile_ref(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and isinstance(value.get("id"), str) and bool(value["id"])
        and isinstance(value.get("revision"), int) and not isinstance(value.get("revision"), bool)
        and value["revision"] >= 1
    )


def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate the measurement plan and return field-specific error messages."""
    plan = settings.get("plan", default_plan)
    if not isinstance(plan, list) or not 1 <= len(plan) <= 20:
        return {"plan": "1 bis 20 Messungen"}
    seen: set[str] = set()
    for index, row in enumerate(plan, 1):
        if not isinstance(row, Mapping):
            return {"plan": f"Messung {index}: Kennung ungültig"}
        row_id = row.get("id")
        if not isinstance(row_id, str) or _PLAN_ID.fullmatch(row_id) is None or row_id in seen:
            return {"plan": f"Messung {index}: Kennung ungültig"}
        seen.add(row_id)
        tool = row.get("tool")
        if not isinstance(tool, str) or tool not in _TOOL_NAMES:
            return {"plan": f"Messung {index}: Messart unbekannt: {tool}"}
        unknown = set(row) - {"id", "tool", "profile"}
        if unknown:
            return {"plan": f"Messung {index}: Eintrag unbekannt: {sorted(unknown)[0]}"}
        if not _valid_profile_ref(row.get("profile")):
            return {"plan": f"Messung {index}: Profil fehlt"}
    return {}


def _profile_value(values: Mapping[str, Any], key: str) -> tuple[bool, Any]:
    current: Any = values
    for part in key.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _profile_value_error(kind: str, key: str, value: Any) -> str | None:
    if key in {"threshold", "min_dynamics", "window"}:
        from marathon.modules.analyse.digital_silence import _db_pattern, _parse, _seconds_pattern

        pattern = _seconds_pattern if key == "window" else _db_pattern
        try:
            number = _parse({"profile": kind}, key, value, pattern)
        except (TypeError, ValueError, OverflowError):
            return "Ungültiger Wert"
        if key == "threshold" and number >= 0:
            return "Ungültiger Wert"
        if key == "min_dynamics" and number <= 0:
            return "Ungültiger Wert"
        if key == "window":
            minimum, maximum = (0.0, 60.0) if kind == "digital_silence" else (0.2, 10.0)
            if not minimum < number <= maximum:
                return "Ungültiger Wert"
    if key in _INTEGER_PROFILE_FIELDS:
        field = next(field for profile in MODULE["profiles"] if profile["kind"] == kind
                     for field in profile["fields"] if field["key"] == key)
        if type(value) is not int or not field["min"] <= value <= field["max"]:
            return "Zahl außerhalb des zulässigen Bereichs"
    if key == "reference_name":
        if (not isinstance(value, str) or value in {".", ".."} or ".." in value
                or "/" in value or "\\" in value or Path(value).is_absolute()
                or PureWindowsPath(value).is_absolute()):
            return "Ungültiger Dateiname"
    if key == "reference_dir" and (not isinstance(value, str) or not value.strip()):
        return "Ungültiger Ordner"
    return None


def validate_profile(kind: str, values: Mapping[str, Any]) -> dict[str, str]:
    """Validate one measurement profile and return field-specific messages."""
    if kind not in _TOOL_NAMES:
        return {"": f"Unbekannte Profilart: {kind}"}
    if not isinstance(values, Mapping) or values.get("tool") != kind:
        return {"tool": "Messart passt nicht zur Profilart"}
    profile_fields = next(profile["fields"] for profile in MODULE["profiles"] if profile["kind"] == kind)
    allowed = {"tool", *(field["key"] for field in profile_fields)}
    unknown = set(values) - allowed
    if unknown:
        return {sorted(unknown)[0]: "Eintrag unbekannt"}
    for field in profile_fields:
        key = field["key"]
        present, value = _profile_value(values, key)
        if field.get("required") and (not present or value is None or value == ""):
            return {key: "Pflichtwert fehlt"}
        if not present or value is None or value == "":
            continue
        if field["type"] == "select" and value not in field.get("options", []):
            return {key: "Ungültige Auswahl"}
        if field["type"] == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return {key: "Zahl erwartet"}
            try:
                number = float(value)
                if not math.isfinite(number) or not field.get("min", -math.inf) <= number <= field.get("max", math.inf):
                    return {key: "Zahl außerhalb des zulässigen Bereichs"}
            except (OverflowError, ValueError):
                return {key: "Zahl erwartet"}
        if field["type"] == "text" and not isinstance(value, str):
            return {key: "Text erwartet"}
        error = _profile_value_error(kind, key, value)
        if error is not None:
            return {key: error}
    return {}


def validate_profile_refs(
    settings: Mapping[str, Any], lookup: Callable[[str], Mapping[str, Any] | None],
) -> dict[str, str]:
    """Validate profile revisions and ensure each profile matches its measurement kind."""
    errors = validate_settings(settings)
    if errors:
        return errors
    for index, row in enumerate(settings.get("plan", default_plan), 1):
        ref = row["profile"]
        profile = lookup(ref["id"])
        if profile is None or ref["revision"] not in profile.get("revisions", set()):
            return {"plan": f"Messung {index}: Profil unbekannt"}
        if profile.get("kind") != row.get("tool"):
            return {"plan": f"Messung {index}: Profil passt nicht zur Messart"}
    return {}


def prepare_job_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the plan and server-resolved profile snapshots before dispatch."""
    errors = validate_settings(settings)
    if errors:
        raise ValueError(f"Messplan: {next(iter(errors.values()))}")
    profiles = settings.get("_profiles")
    for row in settings.get("plan", default_plan):
        ref = row["profile"]
        profile_id = ref["id"]
        snapshot = profiles.get(profile_id) if isinstance(profiles, Mapping) else None
        if not isinstance(snapshot, Mapping):
            raise ValueError(f"Profil fehlt: {profile_id}")
        if type(snapshot.get("revision")) is not int or snapshot["revision"] != ref["revision"]:
            raise ValueError(f"Profilstand fehlt: {profile_id} Revision {ref['revision']}")
        profile_errors = validate_profile(row["tool"], snapshot.get("values"))
        if profile_errors:
            key, message = next(iter(profile_errors.items()))
            field = f"{key}: " if key else ""
            raise ValueError(f"Profil {snapshot.get('name', profile_id)}: {field}{message}")
    return dict(settings)


def _error(message: str) -> ModuleResult:
    return ModuleResult(output="error", log=(message,))


def run(job: ModuleJob) -> ModuleResult:
    """Run the configured media measurements for one asset."""
    plan = job.settings.get("plan", default_plan)
    profiles = job.settings.get("_profiles")
    resolved: list[tuple[str, str, Mapping[str, Any], Callable]] = []
    for row in plan:
        tool = row["tool"]
        ref = row["profile"]
        profile_id = ref["id"]
        snapshot = profiles.get(profile_id) if isinstance(profiles, Mapping) else None
        if not isinstance(snapshot, Mapping):
            return _error(f"Profil fehlt im Job: {profile_id}")
        if type(snapshot.get("revision")) is not int or snapshot["revision"] != ref["revision"]:
            return _error(f"Profilstand fehlt im Job: {profile_id}")
        profile = snapshot.get("values")
        if not isinstance(profile, Mapping) or profile.get("tool") != tool:
            return _error(f"Profil passt nicht zur Messart: {profile_id}")
        module_path = _tool_modules[tool]
        try:
            measurement_module = import_module(module_path)
        except ModuleNotFoundError as error:
            if error.name == module_path:
                return _error(f"Messart fehlt: {tool}")
            raise
        measure = getattr(measurement_module, _measurement_functions[tool], None)
        if not callable(measure):
            return _error(f"Messfunktion fehlt: {tool}")
        section = profile.get("stream") if tool == "stream_specs" else _measurement_sections[tool]
        resolved.append((tool, section, profile, measure))
    return run_measurements(job, resolved)
