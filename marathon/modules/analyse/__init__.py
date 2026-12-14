"""Analysis module for checking media assets against a plan."""

# IMPORTS
from collections.abc import Callable, Mapping
from importlib import import_module
import math
from pathlib import Path
import re
import time
from typing import Any

from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, check_stop
from marathon.modules.analyse.media import MediaAccess, MediaDecodeError, ProbeFailure
from marathon.modules.analyse.plan import CheckResult, _parse_fps, check_profile, check_record, failure_log_lines, truncate_log


# CONFIG
_tool_modules = {
    "stream_specs": "marathon.modules.analyse.stream_specs",
    "digital_silence": "marathon.modules.analyse.digital_silence",
    "audible_sound": "marathon.modules.analyse.audible_sound",
    "sound_quality": "marathon.modules.analyse.sound_quality",
}
default_plan = [{"id": "r_video", "tool": "stream_specs", "profile": None, "must_fail": "Nein"}]
defaults = {"plan": default_plan}
_TOOL_NAMES = ("stream_specs", "digital_silence", "audible_sound", "sound_quality")
_PLAN_ID = re.compile(r"[a-z0-9_]{1,40}\Z")


MODULE = {
    "execution": "worker",
    "id": "analyse",
    "name": "Analyse",
    "category": "Medien",
    "icon": "shield-check",
    "description": "Prüft die Datei des Assets nach dem Prüfplan des Presets.",
    "has_input": True,
    "outputs": [
        {"id": "passed", "label": "Bestanden", "description": "Alle Prüfungen bestanden"},
        {"id": "failed", "label": "Nicht bestanden", "description": "Mindestens eine Prüfung nicht bestanden", "fail_unconnected": True},
        {"id": "error", "label": "Fehler", "description": "Prüfung nach allen Versuchen nicht möglich"},
    ],
    "settings": [
        {
            "key": "plan", "label": "Prüfplan", "type": "rows", "row_id": True,
            "add_label": "Prüfung hinzufügen", "default": default_plan,
            "help": "Alle Prüfungen laufen nacheinander; das Asset besteht, wenn jede Prüfung besteht",
            "columns": [
                {"key": "tool", "label": "Prüftool", "type": "select", "options": list(_TOOL_NAMES)},
                {"key": "profile", "label": "Profil", "type": "profile", "profile_kind_from": "tool"},
                {"key": "must_fail", "label": "Muss scheitern", "type": "select", "options": ["Nein", "Ja"]},
            ],
        },
    ],
    "sort_order": 75,
    "profiles": [
        {"kind": "stream_specs", "label": "Stream-Eigenschaften", "fields": [
            {"key": "stream", "label": "Stream", "type": "select", "options": ["video", "audio"], "required": True},
            {"key": "bitrate_source", "label": "Bitrate-Quelle", "type": "select", "options": ["file", "measured"], "default": "file"},
            {"key": "codec", "label": "Codec", "type": "text"},
            {"key": "codec_name", "label": "Codec-Name", "type": "text"},
            {"key": "width", "label": "Breite", "type": "number"},
            {"key": "height", "label": "Höhe", "type": "number"},
            {"key": "scan", "label": "Abtastung", "type": "select", "options": ["progressive", "interlaced"]},
            {"key": "field_order", "label": "Halbbildfolge", "type": "text"},
            {"key": "fps", "label": "Bildrate", "type": "text"},
            {"key": "avg_frame_rate", "label": "Mittlere Bildrate", "type": "text"},
            {"key": "r_frame_rate", "label": "Bildrate", "type": "text"},
            {"key": "bitrate.min", "label": "Mindest-Bitrate", "type": "text"},
            {"key": "bitrate.max", "label": "Maximal-Bitrate", "type": "text"},
            {"key": "sample_rate", "label": "Abtastrate", "type": "number"},
            {"key": "channels", "label": "Kanäle", "type": "number"},
            {"key": "channel_layout", "label": "Kanalanordnung", "type": "text"},
        ]},
        {"kind": "digital_silence", "label": "Digitale Stille", "fields": [
            {"key": "threshold", "label": "Schwelle", "type": "text", "default": "-60dB", "required": True},
            {"key": "min_active", "label": "Mindestanteil aktiv", "type": "text", "default": "1%", "required": True},
            {"key": "window", "label": "Fenster", "type": "text", "default": "1s"},
        ]},
        {"kind": "audible_sound", "label": "Hörbarer Ton", "fields": [
            {"key": "threshold", "label": "Schwelle", "type": "text", "default": "-60dB", "required": True},
            {"key": "min_dynamics", "label": "Mindestdynamik", "type": "text", "default": "6dB", "required": True},
            {"key": "min_active", "label": "Mindestanteil aktiv", "type": "text", "default": "10%", "required": True},
            {"key": "window", "label": "Fenster", "type": "text", "default": "2s", "required": True},
        ]},
        {"kind": "sound_quality", "label": "Tonqualität", "fields": [
            {"key": "threshold", "label": "Schwelle", "type": "text", "default": "-60dB", "required": True},
            {"key": "min_dynamics", "label": "Mindestdynamik", "type": "text", "default": "6dB", "required": True},
            {"key": "window", "label": "Fenster", "type": "text", "default": "2s", "required": True},
            {"key": "min_high", "label": "Mindesthöhe", "type": "text", "default": "-20dB", "required": True},
            {"key": "max_loudness", "label": "Maximale Lautheit", "type": "text", "default": "-22.5LUFS", "required": True},
            {"key": "max_true_peak", "label": "Maximaler True Peak", "type": "text", "default": "-1dBTP", "required": True},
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
    """Validate the analysis plan and return field-specific error messages."""
    plan = settings.get("plan", default_plan)
    if not isinstance(plan, list) or not 1 <= len(plan) <= 20:
        return {"plan": "1 bis 20 Prüfungen"}
    seen: set[str] = set()
    for index, row in enumerate(plan, 1):
        if not isinstance(row, Mapping):
            return {"plan": f"Prüfung {index}: Kennung ungültig"}
        row_id = row.get("id")
        if not isinstance(row_id, str) or _PLAN_ID.fullmatch(row_id) is None or row_id in seen:
            return {"plan": f"Prüfung {index}: Kennung ungültig"}
        seen.add(row_id)
        tool = row.get("tool")
        if not isinstance(tool, str) or tool not in _TOOL_NAMES:
            return {"plan": f"Prüfung {index}: Prüftool unbekannt: {tool}"}
        if not _valid_profile_ref(row.get("profile")):
            return {"plan": f"Prüfung {index}: Profil fehlt"}
        if row.get("must_fail") not in ("Nein", "Ja"):
            return {"plan": f"Prüfung {index}: Ungültige Auswahl"}
    return {}


_profile_bitrate_pattern = re.compile(r"^[0-9]+(\.[0-9]+)?[kM]?$")


def _profile_value(values: Mapping[str, Any], key: str) -> tuple[bool, Any]:
    current: Any = values
    for part in key.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _profile_value_error(kind: str, key: str, value: Any) -> str | None:
    if key in {"bitrate.min", "bitrate.max"}:
        if not isinstance(value, str) or _profile_bitrate_pattern.fullmatch(value) is None:
            return "Ungültige Bitrate"
    if key == "fps":
        try:
            _parse_fps(value)
        except ValueError:
            return "Ungültiger Wert"
    parser_keys = {
        "threshold", "min_dynamics", "min_high", "max_loudness", "max_true_peak", "min_active", "window",
    }
    if key not in parser_keys:
        return None
    from marathon.modules.analyse.digital_silence import (
        _db_pattern, _parse, _percent_pattern, _seconds_pattern,
    )

    patterns = {"threshold": _db_pattern, "min_dynamics": _db_pattern, "min_high": _db_pattern,
                "min_active": _percent_pattern, "window": _seconds_pattern}
    pattern = patterns.get(key)
    if key in {"max_loudness", "max_true_peak"}:
        from marathon.modules.analyse.sound_quality import dbtp_pattern, lufs_pattern
        pattern = lufs_pattern if key == "max_loudness" else dbtp_pattern
    try:
        _parse({"profile": kind}, key, value, pattern)
    except ValueError:
        return "Ungültiger Wert"
    return None


def validate_profile(kind: str, values: Mapping[str, Any]) -> dict[str, str]:
    """Validate one analysis profile and return field-specific messages."""
    if kind not in _TOOL_NAMES:
        return {"": f"Unbekannte Profilart: {kind}"}
    if not isinstance(values, Mapping) or values.get("tool") != kind:
        return {"tool": "Prüftool passt nicht zur Profilart"}
    fields = next(profile["fields"] for profile in MODULE["profiles"] if profile["kind"] == kind)
    for field in fields:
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
                if not math.isfinite(float(value)) or value <= 0:
                    return {key: "Zahl erwartet"}
            except (OverflowError, ValueError):
                return {key: "Zahl erwartet"}
        if field["type"] == "bool" and not isinstance(value, bool):
            return {key: "Ungültige Auswahl"}
        error = _profile_value_error(kind, key, value)
        if error is not None:
            return {key: error}
    try:
        check_profile(values, kind)
    except ValueError as error:
        message = str(error).removeprefix(f"Profil {kind}: ")
        if message.startswith("Prüftool unbekannt:"):
            return {"tool": message}
        if message.startswith(("Eintrag unbekannt:", "Pflichtwert fehlt:")):
            key = message.split(": ", 1)[1]
            return {key: message if message.startswith("Eintrag unbekannt:") else "Pflichtwert fehlt"}
        if message.startswith("fps:"):
            return {"fps": "Ungültiger Wert"}
        return {"": message}
    return {}

def validate_profile_refs(
    settings: Mapping[str, Any], lookup: Callable[[str], Mapping[str, Any] | None],
) -> dict[str, str]:
    """Validate profile revisions and ensure each profile matches its check tool."""
    plan = settings.get("plan", default_plan)
    for index, row in enumerate(plan, 1):
        ref = row.get("profile")
        if not _valid_profile_ref(ref):
            return {"plan": f"Prüfung {index}: Profil unbekannt"}
        profile = lookup(ref["id"])
        if profile is None or ref["revision"] not in profile.get("revisions", set()):
            return {"plan": f"Prüfung {index}: Profil unbekannt"}
        if profile.get("kind") != row.get("tool"):
            return {"plan": f"Prüfung {index}: Profil passt nicht zum Prüftool"}
    return {}


def prepare_job_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Validate settings and copy them after checking the server-supplied profile snapshot."""
    errors = validate_settings(settings)
    if errors:
        raise ValueError(f"Prüfplan: {next(iter(errors.values()))}")
    profiles = settings.get("_profiles")
    for row in settings.get("plan", default_plan):
        ref = row["profile"]
        if not isinstance(profiles, Mapping) or ref["id"] not in profiles:
            raise ValueError(f"Profil fehlt: {ref['id']}")
    return dict(settings)

def _error_report(source: Path, actual: str) -> dict[str, Any]:
    failure = {"criterion": "lesbar", "expected": "ja", "actual": actual}
    return {
        "file": str(source), "duration": None, "passed": False,
        "checks": [{
            "tool": "ffprobe", "profile": "", "must_fail": False, "status": "nicht bestanden",
            "failures": [failure], "info": [],
        }],
    }


def run(job: ModuleJob) -> ModuleResult:
    """Run the configured analysis checks for one asset and return a report."""
    check_stop(job.stop)
    source = Path(job.asset_path)
    if not source.is_file():
        raise RuntimeError(f"Datei nicht gefunden: {source}")
    plan = job.settings.get("plan", default_plan)
    profiles = job.settings.get("_profiles")
    resolved: list[tuple[Mapping[str, Any], str, Mapping[str, Any], Any]] = []
    for row in plan:
        profile_id = row["profile"]["id"]
        if not isinstance(profiles, Mapping) or profile_id not in profiles:
            return ModuleResult(output="error", log=(f"Profil fehlt im Job: {profile_id}",))
        profile_entry = profiles[profile_id]
        profile_name = profile_entry["name"]
        profile = check_profile(profile_entry["values"], row["tool"])
        module_path = _tool_modules[row["tool"]]
        try:
            tool_module = import_module(module_path)
        except ModuleNotFoundError as error:
            if error.name == module_path:
                return ModuleResult(output="error", log=(f"Prüftool fehlt: {row['tool']}",))
            raise
        resolved.append((row, profile_name, profile, tool_module))
    check_stop(job.stop)
    ffmpeg_dir = job.tool("ffmpeg")
    current_index = 0
    count = len(resolved)
    started = time.monotonic()
    last_progress_at = float("-inf")

    def report_progress(done: float, rate: float | None = None, eta_s: float | None = None) -> None:
        nonlocal last_progress_at
        now = time.monotonic()
        if now - last_progress_at < 1:
            return
        last_progress_at = now
        job.report_progress(done, rate=rate, unit="x", eta_s=eta_s)

    def report_check_progress(fraction: float) -> None:
        done = (current_index + fraction) / count
        elapsed = time.monotonic() - started
        rate = done / elapsed if elapsed > 0 else None
        eta_s = (1 - done) / rate if rate and rate > 0 else None
        report_progress(done, rate, eta_s)

    media: MediaAccess | None = None
    try:
        try:
            media = MediaAccess(job, Path(ffmpeg_dir), source, report_check_progress)
        except ProbeFailure as error:
            report = _error_report(source, str(error))
            check = report["checks"][0]
            log = (f"Analyse nicht bestanden: ffprobe: lesbar Soll ja Ist {error}",)
            return ModuleResult(output="failed", log=log, report=report)
        records: list[dict[str, Any]] = []
        for current_index, (row, profile_name, profile, tool_module) in enumerate(resolved):
            check_stop(job.stop)
            try:
                result = tool_module.check(media.probe, profile, media)
            except MediaDecodeError as error:
                raise RetryableError(
                    f"Analyse fehlgeschlagen: {row['tool']}({profile_name}): {error}"
                ) from error
            check_stop(job.stop)
            if not isinstance(result, CheckResult):
                raise TypeError(f"Prüftool {row['tool']} lieferte kein CheckResult")
            record = check_record(row["tool"], profile_name, row["must_fail"] == "Ja", result)
            records.append(record)
            report_progress((current_index + 1) / count)
        passed = all(record["status"] == "bestanden" for record in records)
        logs = failure_log_lines(records)
        if passed:
            logs = [f"Analyse bestanden: {len(records)} Prüfungen"]
        report = {
            "file": str(source), "duration": media.duration, "passed": passed, "checks": records,
        }
        return ModuleResult(output="passed" if passed else "failed", log=truncate_log(logs), report=report)
    finally:
        if media is not None:
            media.close()
