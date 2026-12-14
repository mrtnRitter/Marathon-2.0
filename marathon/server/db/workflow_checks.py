"""Read module setting issues from workflow graph versions."""

# IMPORTS
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.modules import catalog_module, validate_module_profile_refs
from marathon.server.db.profile_writes import profile_lookup


# FUNC
def invalid_modules(
    modules: Iterable[Mapping[str, Any]],
    lookup: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> list[dict[str, str]]:
    """Return invalid modules as name-sorted ID and name records."""
    invalid = []
    for module in modules:
        module_type = catalog_module(module["type_id"])
        validator = getattr(module_type, "validate_settings", None) if module_type is not None else None
        settings = module["settings"]
        invalid_settings = validator is not None and validator(settings)
        invalid_profiles = lookup is not None and validate_module_profile_refs(
            module["type_id"], settings, lookup
        )
        if invalid_settings or invalid_profiles:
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
    return invalid_modules(rows, profile_lookup(connection))


def workflow_issues(connection: Connection, workflow_id: str) -> list[str]:
    """Return distinct invalid module names in deterministic name and ID order."""
    return list(dict.fromkeys(module["name"] for module in workflow_invalid_modules(connection, workflow_id)))
