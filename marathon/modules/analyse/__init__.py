"""Analysis module for checking media assets against a plan."""

# IMPORTS
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
import re
import time
from typing import Any

from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, check_stop
from marathon.modules.analyse.media import MediaAccess, MediaDecodeError, ProbeFailure
from marathon.modules.analyse.plan import CheckResult, check_record, failure_log_lines, load_profile, profile_names, truncate_log


# CONFIG
_tool_modules = {
    "stream_specs": "marathon.modules.analyse.stream_specs",
    "digital_silence": "marathon.modules.analyse.digital_silence",
    "audible_sound": "marathon.modules.analyse.audible_sound",
    "sound_quality": "marathon.modules.analyse.sound_quality",
}
default_plan = [
    {"id": "r_video", "tool": "stream_specs", "profile": "video_1080p_10mbit", "must_fail": "Nein"},
    {"id": "r_audio", "tool": "stream_specs", "profile": "audio_aac_stereo", "must_fail": "Nein"},
    {"id": "r_silence", "tool": "digital_silence", "profile": "keine_stille", "must_fail": "Nein"},
]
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
                {"key": "profile", "label": "Profil", "type": "select", "options": profile_names()},
                {"key": "must_fail", "label": "Muss scheitern", "type": "select", "options": ["Nein", "Ja"]},
            ],
        },
    ],
    "sort_order": 75,
}


# FUNC
def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate the analysis plan and return field-specific error messages."""
    errors: dict[str, str] = {}
    plan = settings.get("plan", default_plan)
    if not isinstance(plan, list) or not 1 <= len(plan) <= 20:
        return {"plan": "1 bis 20 Prüfungen"}
    seen: set[str] = set()
    names = set(profile_names())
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
        profile = row.get("profile")
        if not isinstance(profile, str) or profile not in names:
            return {"plan": f"Prüfung {index}: Profil unbekannt: {profile}"}
        try:
            profile_tool = load_profile(profile)["tool"]
        except ValueError:
            return {"plan": f"Prüfung {index}: Profil unbekannt: {profile}"}
        if profile_tool != tool:
            return {"plan": f"Prüfung {index}: Profil passt nicht zum Prüftool"}
        if row.get("must_fail") not in ("Nein", "Ja"):
            return {"plan": f"Prüfung {index}: Ungültige Auswahl"}
    return errors


def prepare_job_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Copy settings and load every profile used by the analysis plan for the worker job."""
    errors = validate_settings(settings)
    if errors:
        raise ValueError(f"Prüfplan: {errors['plan']}")
    prepared = dict(settings)
    plan = settings.get("plan", default_plan)
    names = dict.fromkeys(row["profile"] for row in plan)
    prepared["_profiles"] = {name: load_profile(name) for name in names}
    return prepared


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
    resolved: list[tuple[Mapping[str, Any], Mapping[str, Any], Any]] = []
    for row in plan:
        profile_name = row["profile"]
        if not isinstance(profiles, Mapping) or profile_name not in profiles:
            return ModuleResult(output="error", log=(f"Profil fehlt im Job: {profile_name}",))
        profile = profiles[profile_name]
        module_path = _tool_modules[row["tool"]]
        try:
            tool_module = import_module(module_path)
        except ModuleNotFoundError as error:
            if error.name == module_path:
                return ModuleResult(output="error", log=(f"Prüftool fehlt: {row['tool']}",))
            raise
        resolved.append((row, profile, tool_module))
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
        for current_index, (row, profile, tool_module) in enumerate(resolved):
            check_stop(job.stop)
            try:
                result = tool_module.check(media.probe, profile, media)
            except MediaDecodeError as error:
                raise RetryableError(
                    f"Analyse fehlgeschlagen: {row['tool']}({row['profile']}): {error}"
                ) from error
            check_stop(job.stop)
            if not isinstance(result, CheckResult):
                raise TypeError(f"Prüftool {row['tool']} lieferte kein CheckResult")
            record = check_record(row["tool"], row["profile"], row["must_fail"] == "Ja", result)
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
