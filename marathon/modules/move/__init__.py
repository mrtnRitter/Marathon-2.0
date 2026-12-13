"""Move an asset file to a configured destination folder."""

# IMPORTS
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from marathon.modules._files import NameConflict, move_file
from marathon.modules._job import ModuleJob, ModuleResult, check_stop
from marathon.modules._pattern import (
    PatternError, check_name_text, has_pattern, render_pattern, static_base, validate_pattern,
)
from marathon.common.path_ref import parse_path_ref, validate_path_ref


# CONFIG
defaults = {"target": "", "name_pattern": "", "parallel": 1}
MODULE = {
    "execution": "worker",
    "id": "move_file",
    "name": "Datei verschieben",
    "category": "Dateien",
    "icon": "move",
    "description": "Verschiebt die Datei des Assets unter ihrem Originalnamen in den Zielordner.",
    "has_input": True,
    "outputs": [
        {"id": "success", "label": "Erfolg", "description": "Datei liegt im Zielordner"},
        {"id": "error", "label": "Fehler", "description": "Verschieben fehlgeschlagen oder Name im Ziel belegt"},
    ],
    "settings": [
        {
            "key": "target",
            "label": "Zielordner",
            "type": "path",
            "default": "",
            "help": "Echtes Verschieben nur auf demselben Laufwerk bzw. derselben Freigabe. Liegt das Ziel woanders, wird die Datei kopiert und die Quelle gelöscht – ohne Checksumme.",
        },
        {
            "key": "name_pattern",
            "label": "Dateiname",
            "type": "text",
            "default": "",
            "help": "Leer = Originalname, z. B. {identifier}__{title}.{ext}",
        },
        {
            "key": "parallel",
            "label": "Parallele Verarbeitung",
            "type": "number",
            "default": 1,
            "min": 1,
            "max": 16,
            "help": "So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom",
        },
    ],
    "sort_order": 40,
}


# FUNC
def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate move-file settings and return field-specific error messages."""
    errors = {}
    target = settings.get("target", defaults["target"])
    target_error = validate_path_ref(target)
    if target_error:
        errors["target"] = target_error
    else:
        pattern_error = validate_pattern(parse_path_ref(target).path)
        if pattern_error:
            errors["target"] = pattern_error

    name_pattern = settings.get("name_pattern", defaults["name_pattern"])
    if not isinstance(name_pattern, str):
        errors["name_pattern"] = "Text erwartet"
    else:
        pattern_error = validate_pattern(name_pattern)
        if pattern_error:
            errors["name_pattern"] = pattern_error
        else:
            name_error = check_name_text(name_pattern)
            if name_error:
                errors["name_pattern"] = name_error

    parallel = settings.get("parallel", defaults["parallel"])
    if type(parallel) is not int or not 1 <= parallel <= 16:
        errors["parallel"] = "Ganze Zahl von 1 bis 16"
    return errors


def run(job: ModuleJob) -> ModuleResult:
    """Move the input file to the configured folder and report the result."""
    errors = validate_settings(job.settings)
    labels = {"target": "Zielordner", "name_pattern": "Dateiname", "parallel": "Parallele Verarbeitung"}
    for key, label in labels.items():
        if key in errors:
            raise ValueError(f"{label}: {errors[key]}")

    check_stop(job.stop)
    source = Path(job.asset_path)
    if not source.is_file():
        return ModuleResult(output="error", log=(f"Quelldatei nicht gefunden: {source}",))

    target_path = parse_path_ref(job.settings.get("target", defaults["target"])).path
    if has_pattern(target_path):
        base = static_base(target_path)
        if not Path(base).is_dir():
            return ModuleResult(output="error", log=(f"Zielordner nicht gefunden: {base}",))
        try:
            target_dir = Path(render_pattern(target_path, job.metadata, job.asset_path))
        except PatternError as error:
            return ModuleResult(output="error", log=(str(error),))
    else:
        target_dir = Path(target_path)
        if not target_dir.is_dir():
            return ModuleResult(output="error", log=(f"Zielordner nicht gefunden: {target_dir}",))

    name_pattern = job.settings.get("name_pattern", defaults["name_pattern"])
    try:
        name = render_pattern(name_pattern, job.metadata, job.asset_path) if name_pattern else source.name
    except PatternError as error:
        return ModuleResult(output="error", log=(str(error),))
    if not name or name in {".", ".."}:
        return ModuleResult(output="error", log=(f"Ungültiger Dateiname: {name}",))
    if has_pattern(target_path):
        try:
            target_dir.resolve().relative_to(Path(base).resolve())
        except (OSError, ValueError):
            return ModuleResult(output="error", log=(f"Zielordner außerhalb der statischen Basis: {target_dir}",))
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return ModuleResult(output="error", log=(f"Verschieben fehlgeschlagen: {error}",))

    target = target_dir / name
    try:
        moved = move_file(source, target, job.stop, job.report_progress)
    except NameConflict as error:
        return ModuleResult(output="error", log=(str(error),))
    except OSError as error:
        return ModuleResult(output="error", log=(f"Verschieben fehlgeschlagen: {error}",))

    log = (f"Verschoben nach {target}",) + (() if moved else (
        "Quelle und Ziel liegen nicht auf demselben Laufwerk: Datei wurde kopiert und die Quelle gelöscht (ohne Checksumme)",
    ))
    return ModuleResult(output="success", log=log, asset_path=str(target))
