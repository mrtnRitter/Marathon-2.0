"""Copy an asset file into a target directory as a new asset."""

# IMPORTS
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from marathon.modules._files import ChecksumMismatch, NameConflict, checksum_algorithms, copy_file, free_name
from marathon.modules._job import ModuleJob, ModuleResult, SpawnedAsset, check_stop
from marathon.modules._pattern import (
    PatternError, check_name_text, has_pattern, render_pattern, static_base, validate_pattern,
)
from marathon.common.path_ref import parse_path_ref, validate_path_ref


# CONFIG
defaults = {"target": "", "name_pattern": "", "checksum": "Keine", "numbered": False, "parallel": 1}
MODULE = {
    "execution": "worker",
    "id": "copy_file",
    "name": "Datei kopieren",
    "category": "Dateien",
    "icon": "copy",
    "description": "Kopiert die Datei des Assets unter ihrem Originalnamen in den Zielordner. Die Kopie läuft als neues Asset über „Erfolg“ weiter, das bisherige Asset über „Original“.",
    "has_input": True,
    "outputs": [
        {"id": "success", "label": "Erfolg", "description": "Die Kopie läuft als neues Asset weiter"},
        {"id": "original", "label": "Original", "description": "Das bisherige Asset läuft weiter"},
        {"id": "error", "label": "Fehler", "description": "Kopieren fehlgeschlagen oder Checksumme stimmt nicht"},
    ],
    "settings": [
        {
            "key": "target",
            "label": "Zielordner",
            "type": "path",
            "default": "",
            "help": "Lokaler Pfad, Laufwerksbuchstabe oder Netzpfad (\\\\server\\freigabe)",
        },
        {
            "key": "name_pattern",
            "label": "Dateiname",
            "type": "text",
            "default": "",
            "help": "Leer = Originalname, z. B. {identifier}__{title}.{ext}",
        },
        {
            "key": "checksum",
            "label": "Checksumme",
            "type": "select",
            "options": ["Keine", "MD5", "SHA-256"],
            "default": "Keine",
            "help": "Mit Checksumme gilt die Kopie erst als erfolgreich, wenn die Prüfsummen von Quelle und Kopie übereinstimmen",
        },
        {
            "key": "numbered",
            "label": "Namenskonflikt lösen",
            "type": "boolean",
            "default": False,
            "help": "Ist der Name im Ziel belegt, wird _1, _2 … angehängt; sonst Fehler",
        },
        {
            "key": "parallel",
            "label": "Parallele Verarbeitung",
            "type": "number",
            "default": 1,
            "min": 1,
            "max": 16,
            "help": "So viele Assets bearbeitet ein Job gleichzeitig, jedes in einem eigenen Strom",
        }
    ],
    "sort_order": 30,
}


# FUNC
def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate copy settings and return field-specific error messages."""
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

    checksum = settings.get("checksum", defaults["checksum"])
    if checksum not in ("Keine", "MD5", "SHA-256"):
        errors["checksum"] = "Ungültige Auswahl"

    if not isinstance(settings.get("numbered", defaults["numbered"]), bool):
        errors["numbered"] = "Ja oder Nein erwartet"
    parallel = settings.get("parallel", defaults["parallel"])
    if type(parallel) is not int or not 1 <= parallel <= 16:
        errors["parallel"] = "Ganze Zahl von 1 bis 16"
    return errors


def run(job: ModuleJob) -> ModuleResult:
    """Copy the input file and route the copy to success."""
    errors = validate_settings(job.settings)
    labels = {
        "target": "Zielordner",
        "name_pattern": "Dateiname",
        "checksum": "Checksumme",
        "numbered": "Namenskonflikt lösen",
        "parallel": "Parallele Verarbeitung",
    }
    for key, label in labels.items():
        if key in errors:
            raise ValueError(f"{label}: {errors[key]}")

    check_stop(job.stop)
    source = Path(job.asset_path)
    if not source.is_file():
        return ModuleResult(output="error", log=(f"Quelldatei nicht gefunden: {source}",))

    target_path = parse_path_ref(job.settings.get("target", defaults["target"])).path
    patterned_target = has_pattern(target_path)
    if patterned_target:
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
    if patterned_target:
        try:
            target_dir.resolve().relative_to(Path(base).resolve())
        except (OSError, ValueError):
            return ModuleResult(output="error", log=(f"Zielordner außerhalb der statischen Basis: {target_dir}",))
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return ModuleResult(output="error", log=(f"Kopieren fehlgeschlagen: {error}",))

    checksum = job.settings.get("checksum", defaults["checksum"])
    numbered = job.settings.get("numbered", defaults["numbered"])
    try:
        target = free_name(target_dir, name, numbered)
        digest = copy_file(source, target, job.stop, checksum_algorithms.get(checksum), job.report_progress)
    except (NameConflict, ChecksumMismatch) as error:
        return ModuleResult(output="error", log=(str(error),))
    except OSError as error:
        return ModuleResult(output="error", log=(f"Kopieren fehlgeschlagen: {error}",))

    log = (f"Kopiert nach {target}",) + ((f"{checksum} geprüft: {digest}",) if digest else ())
    spawned = SpawnedAsset(path=str(target), output="success", log=(f"Kopie von {source}",))
    return ModuleResult(output="original", log=log, spawned=(spawned,))
