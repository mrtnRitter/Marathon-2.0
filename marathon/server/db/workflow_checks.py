"""Read module setting issues from workflow graph versions."""

# IMPORTS
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.modules import catalog_module


# FUNC
def invalid_modules(modules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Return invalid modules as name-sorted ID and name records."""
    invalid = []
    for module in modules:
        module_type = catalog_module(module["type_id"])
        validator = getattr(module_type, "validate_settings", None) if module_type is not None else None
        if validator is not None and validator(module["settings"]):
            invalid.append({"id": module["id"], "name": module["name"]})
    return sorted(invalid, key=lambda module: (module["name"], module["id"]))


def workflow_invalid_modules(connection: Connection, workflow_id: str) -> list[dict[str, str]]:
    """Return one sorted invalid-module record per module in the current version."""
    rows = connection.execute(
        text(
            "SELECT module.id, module.name, module.type_id, module.settings "
            "FROM workflows AS workflow "
            "JOIN workflow_modules AS module ON module.workflow_id = workflow.id "
            "AND module.version = workflow.current_version "
            "WHERE workflow.id = :workflow_id "
            "ORDER BY module.name, module.id"
        ),
        {"workflow_id": workflow_id},
    ).mappings()
    return invalid_modules(rows)


def workflow_issues(connection: Connection, workflow_id: str) -> list[str]:
    """Return distinct invalid module names in deterministic name and ID order."""
    return list(dict.fromkeys(module["name"] for module in workflow_invalid_modules(connection, workflow_id)))
