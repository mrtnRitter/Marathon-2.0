"""Delete an asset file or directory below a configured allowed root."""

# IMPORTS
from collections.abc import Mapping
import os
import re
import threading
from typing import Any

from marathon.common.path_ref import parse_path_ref, validate_path_ref
from marathon.modules._job import ModuleJob, ModuleResult, check_stop


# CONFIG
defaults = {"allowed_root": "", "source": "Datei oder Ordner des Assets", "metadata_key": ""}
_sources = ("Datei oder Ordner des Assets", "Pfad aus Metadatum")
_metadata_key_pattern = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MODULE = {
    "execution": "worker",
    "id": "delete_file",
    "name": "Löschen",
    "category": "Dateien",
    "icon": "trash",
    "description": "Löscht die Datei oder den Ordner des Assets oder einen Pfad aus einem Metadatum – nur unterhalb des erlaubten Bereichs.",
    "has_input": True,
    "outputs": [
        {"id": "success", "label": "Erfolg", "description": "Gelöscht"},
        {"id": "error", "label": "Fehler", "description": "Nicht gelöscht"},
    ],
    "settings": [
        {
            "key": "allowed_root",
            "label": "Erlaubter Bereich",
            "type": "path",
            "default": "",
            "help": "Gelöscht wird nur unterhalb dieses Ordners",
        },
        {
            "key": "source",
            "label": "Was löschen",
            "type": "select",
            "default": "Datei oder Ordner des Assets",
            "options": ["Datei oder Ordner des Assets", "Pfad aus Metadatum"],
        },
        {
            "key": "metadata_key",
            "label": "Metadatum",
            "type": "text",
            "default": "",
            "help": "Schlüssel mit dem Pfad, z. B. restore_master",
        },
    ],
    "sort_order": 55,
}


# FUNC
def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate delete-file settings and return field-specific errors."""
    errors = {}
    allowed_root = settings.get("allowed_root", defaults["allowed_root"])
    root_error = validate_path_ref(allowed_root)
    if root_error:
        errors["allowed_root"] = root_error

    source = settings.get("source", defaults["source"])
    if source not in _sources:
        errors["source"] = "Ungültige Auswahl"

    if source == "Pfad aus Metadatum":
        metadata_key = settings.get("metadata_key", defaults["metadata_key"])
        if not isinstance(metadata_key, str) or not _metadata_key_pattern.fullmatch(metadata_key):
            errors["metadata_key"] = "Schlüssel fehlt oder ist ungültig"
    return errors


def _is_link_or_junction(path: str) -> bool:
    is_junction = getattr(os.path, "isjunction", lambda _path: False)
    return os.path.islink(path) or is_junction(path)


def _normalize(path: str) -> str:
    return os.path.normpath(os.path.abspath(path))


def _remove_tree(path: str, stop: threading.Event) -> int:
    count = 0
    with os.scandir(path) as entries:
        for entry in entries:
            check_stop(stop)
            entry_path = entry.path
            if _is_link_or_junction(entry_path):
                if getattr(os.path, "isjunction", lambda _path: False)(entry_path):
                    os.rmdir(entry_path)
                elif os.name == "nt" and entry.is_dir(follow_symlinks=True):
                    os.rmdir(entry_path)
                else:
                    os.unlink(entry_path)
            elif entry.is_dir(follow_symlinks=False):
                count += _remove_tree(entry_path, stop)
            else:
                os.unlink(entry_path)
                count += 1
    os.rmdir(path)
    return count


def run(job: ModuleJob) -> ModuleResult:
    """Delete the selected asset path only when it is safely below allowed_root."""
    errors = validate_settings(job.settings)
    labels = {"allowed_root": "Erlaubter Bereich", "source": "Was löschen", "metadata_key": "Metadatum"}
    for key in ("allowed_root", "source", "metadata_key"):
        if key in errors:
            raise ValueError(f"{labels[key]}: {errors[key]}")

    check_stop(job.stop)
    source = job.settings.get("source", defaults["source"])
    if source == "Pfad aus Metadatum":
        metadata_key = job.settings.get("metadata_key", defaults["metadata_key"])
        raw_target = job.metadata.get(metadata_key)
        if raw_target is None or raw_target == "":
            return ModuleResult(output="error", log=(f"Metadatum fehlt: {metadata_key}",))
    else:
        raw_target = job.asset_path

    if not isinstance(raw_target, str) or not os.path.isabs(raw_target):
        return ModuleResult(output="error", log=(f"Pfad ist nicht absolut: {raw_target}",))

    root_raw = parse_path_ref(job.settings.get("allowed_root", defaults["allowed_root"])).path
    root = _normalize(root_raw)
    target = _normalize(raw_target)
    normalized_root = os.path.normcase(root)
    normalized_target = os.path.normcase(target)
    try:
        common = os.path.normcase(os.path.commonpath((root, target)))
    except ValueError:
        common = ""
    if normalized_target == normalized_root or common != normalized_root:
        return ModuleResult(output="error", log=(f"Außerhalb des erlaubten Bereichs: {target}",))

    if not os.path.isdir(root) or _is_link_or_junction(root):
        return ModuleResult(output="error", log=(f"Erlaubter Bereich nicht gefunden: {root}",))

    relative_parts = os.path.relpath(target, root).split(os.sep)
    current = root
    for part in relative_parts:
        current = os.path.join(current, part)
        if _is_link_or_junction(current):
            return ModuleResult(output="error", log=(f"Pfad enthält eine Verknüpfung: {current}",))

    if not os.path.exists(target):
        return ModuleResult(output="error", log=(f"Nicht gefunden: {target}",))

    try:
        if os.path.isdir(target):
            count = _remove_tree(target, job.stop)
            message = f"Gelöscht: {target} ({count} Dateien)"
        else:
            os.unlink(target)
            message = f"Gelöscht: {target}"
    except OSError as error:
        return ModuleResult(output="error", log=(f"Löschen unvollständig: {error}",))
    return ModuleResult(output="success", log=(message,))
