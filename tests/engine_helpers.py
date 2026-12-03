"""Shared helpers for engine tests."""



# IMPORTS

from datetime import datetime, timezone



# STATIC

NOW = datetime(2025, 3, 4, 12, 0, tzinfo=timezone.utc)



# FUNC

def _module(module_id: str, type_id: str, name: str | None = None) -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": name or module_id,
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": {},
        "locked": False,
    }

def _connection(source: str, output: str, target: str) -> dict:
    return {"source_module_id": source, "source_output_id": output, "target_module_id": target}
