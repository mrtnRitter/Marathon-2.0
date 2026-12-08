"""Structured references for local and network filesystem paths."""

# IMPORTS
from collections.abc import Mapping
from dataclasses import dataclass
import re


# CONFIG
_NETWORK_PATH_PATTERN = re.compile(r"^\\\\[^\\/]+[\\/][^\\/]+")
_DRIVE_PATH_PATTERN = re.compile(r"^[A-Za-z]:[\\/]")


# FUNC
@dataclass(frozen=True)
class PathRef:
    """A filesystem path and, for local paths, its selected worker."""

    location: str
    worker_id: str | None
    path: str


def path_location(path: str) -> str:
    """Return whether a path points to a network share or a local location."""
    return "network" if path.strip().startswith("\\\\") else "local"


def validate_path(raw: str) -> str | None:
    """Return a validation message for a non-absolute path, or None."""
    path = raw.strip()
    if not path:
        return "Ordner fehlt"
    if path.startswith("\\\\"):
        if _NETWORK_PATH_PATTERN.match(path):
            return None
        return "Netzpfad braucht Server und Freigabe: \\\\server\\freigabe"
    if _DRIVE_PATH_PATTERN.match(path) or path.startswith("/"):
        return None
    return "Pfad muss absolut sein, z. B. D:\\Ingest oder \\\\server\\freigabe"


def parse_path_ref(value: object) -> PathRef:
    """Parse a legacy path string or a structured path reference."""
    if isinstance(value, str):
        path = value.strip()
        return PathRef(path_location(path), None, path)
    if not isinstance(value, Mapping):
        raise ValueError("Pfad erwartet")

    allowed_keys = {"location", "worker_id", "path"}
    for key in value:
        if key not in allowed_keys:
            raise ValueError(f"Pfad: unbekannte Angabe: {key}")

    raw_path = value.get("path")
    if not isinstance(raw_path, str):
        raise ValueError("Pfad erwartet")
    path = raw_path.strip()

    worker_id = value.get("worker_id")
    if worker_id is not None and (not isinstance(worker_id, str) or not worker_id):
        raise ValueError("Rechner: Text erwartet")

    inferred_location = path_location(path)
    location = value.get("location", inferred_location)
    if location not in ("network", "local") or location != inferred_location:
        raise ValueError("Ort passt nicht zum Pfad")
    if location == "network" and worker_id is not None:
        raise ValueError("Netzwerkpfade gehören zu keinem Rechner")
    return PathRef(location, worker_id, path)


def path_ref_dict(ref: PathRef) -> dict[str, str | None]:
    """Return a path reference as a JSON-compatible dictionary."""
    return {"location": ref.location, "worker_id": ref.worker_id, "path": ref.path}


def validate_path_ref(value: object) -> str | None:
    """Validate a path reference's structure, path syntax, and worker choice."""
    try:
        ref = parse_path_ref(value)
    except ValueError as error:
        return str(error)
    path_error = validate_path(ref.path)
    if path_error:
        return path_error
    if ref.location == "local" and ref.worker_id is None:
        return "Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen"
    return None
