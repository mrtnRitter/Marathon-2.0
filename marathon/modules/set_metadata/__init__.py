"""Set asset metadata to fixed values or rendered patterns."""

# IMPORTS
from collections.abc import Mapping
import re
from typing import Any

from marathon.modules._job import ModuleJob, ModuleResult
from marathon.modules._pattern import PatternError, render_pattern, validate_pattern


# CONFIG
MODULE = {
    "execution": "engine",
    "id": "set_metadata",
    "name": "Metadaten setzen",
    "category": "Daten",
    "icon": "tag",
    "description": "Setzt Metadaten des Assets auf feste Werte oder Muster.",
    "has_input": True,
    "outputs": [
        {"id": "success", "label": "Erfolg", "description": "Metadaten sind gesetzt"},
        {"id": "error", "label": "Fehler", "description": "Ein Wert für das Muster fehlt"},
    ],
    "settings": [{
        "key": "entries",
        "label": "Einträge",
        "type": "rows",
        "default": [],
        "add_label": "Eintrag hinzufügen",
        "columns": [
            {"key": "key", "label": "Schlüssel", "type": "text"},
            {
                "key": "value",
                "label": "Wert",
                "type": "text",
                "help": "Fester Wert oder Muster, z. B. {collection}_{name}",
            },
        ],
    }],
    "sort_order": 65,
    "instant": True,
}


# FUNC
def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate metadata entry keys and pattern values."""
    entries = settings.get("entries", [])
    if not isinstance(entries, list) or not entries:
        return {"entries": "Mindestens ein Eintrag"}

    seen: set[str] = set()
    reserved = {"path", "source_path", "name", "ext"}
    key_pattern = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
    for index, entry in enumerate(entries, start=1):
        key = entry.get("key") if isinstance(entry, Mapping) else None
        value = entry.get("value") if isinstance(entry, Mapping) else None
        if not isinstance(key, str) or key_pattern.fullmatch(key) is None:
            return {"entries": f"Eintrag {index}: Schlüssel ungültig"}
        if key in reserved:
            return {"entries": f"Eintrag {index}: Schlüssel {key} ist reserviert"}
        if key in seen:
            return {"entries": f"Eintrag {index}: Schlüssel doppelt: {key}"}
        seen.add(key)
        if not isinstance(value, str):
            return {"entries": f"Eintrag {index}: Muster muss Text sein"}
        pattern_error = validate_pattern(value)
        if pattern_error is not None:
            return {"entries": f"Eintrag {index}: {pattern_error}"}
    return {}


def run(job: ModuleJob) -> ModuleResult:
    """Render all configured values and return them as metadata changes."""
    metadata = {}
    try:
        for entry in job.settings.get("entries", []):
            metadata[entry["key"]] = render_pattern(
                entry["value"], job.metadata, job.asset_path or None
            )
    except PatternError as error:
        return ModuleResult(output="error", log=(str(error),))
    return ModuleResult(output="success", metadata=metadata)
