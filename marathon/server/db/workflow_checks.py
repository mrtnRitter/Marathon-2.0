"""Read module setting issues and revision notices from workflow graphs."""

# IMPORTS
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.modules import (
    catalog_module,
    profile_refs as module_profile_refs,
    validate_module_profile_refs,
)
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.profile_writes import profile_lookup, profile_refs as profile_reference_info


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


def workflow_notices(
    connection: Connection, workflow_id: str, user: AuthUser | None = None,
) -> list[dict[str, str]]:
    """Return stale or deleted preset and profile references in module order."""
    rows = connection.execute(
        text(
            "SELECT module.id, module.name, module.type_id, module.settings, "
            "preset.id AS found_preset_id, preset.revision AS current_preset_revision, "
            "preset.deleted_at AS preset_deleted_at, preset.name AS preset_name, preset_revision.hidden_keys "
            "FROM workflows AS workflow "
            "JOIN workflow_modules AS module ON module.workflow_id = workflow.id "
            "AND module.version = workflow.current_version "
            "LEFT JOIN presets AS preset ON preset.id = module.settings->'_preset'->>'id' "
            "LEFT JOIN preset_revisions AS preset_revision ON preset_revision.preset_id = preset.id "
            "AND preset_revision.revision::text = module.settings->'_preset'->>'revision' "
            "WHERE workflow.id = :workflow_id"
        ),
        {"workflow_id": workflow_id},
    ).mappings().all()
    rows = sorted(rows, key=lambda row: (row["name"], row["id"]))
    if not rows:
        return []

    filter_hidden = user is not None and not user.is_admin
    profile_refs_by_module: dict[str, list[dict[str, Any]]] = {}
    all_profile_ids: list[str] = []
    for row in rows:
        settings = row["settings"] if isinstance(row["settings"], Mapping) else {}
        hidden_keys = set(row["hidden_keys"] or []) if filter_hidden else set()

        refs = []
        module_type = catalog_module(row["type_id"])
        setting_specs = module_type.MODULE.get("settings", []) if module_type is not None else []
        for setting in setting_specs:
            setting_key = setting.get("key")
            if setting_key is None or filter_hidden and setting_key in hidden_keys:
                continue
            refs.extend(module_profile_refs(row["type_id"], {setting_key: settings.get(setting_key)}))
        profile_refs_by_module[row["id"]] = refs
        all_profile_ids.extend(ref["id"] for ref in refs)

    profile_info = profile_reference_info(connection, all_profile_ids)
    notices: list[tuple[str, str, dict[str, str]]] = []
    noticed_refs: set[tuple[str, str, str]] = set()
    for row in rows:
        settings = row["settings"] if isinstance(row["settings"], Mapping) else {}
        reference = settings.get("_preset")
        hidden_keys = set(row["hidden_keys"] or []) if filter_hidden else set()
        has_preset_ref = (
            isinstance(reference, Mapping)
            and isinstance(reference.get("id"), str)
            and bool(reference["id"])
            and isinstance(reference.get("revision"), int)
            and not isinstance(reference.get("revision"), bool)
            and reference["revision"] >= 1
        )
        if has_preset_ref and not (filter_hidden and "_preset" in hidden_keys):
            if (
                row["found_preset_id"] is None
                or row["preset_deleted_at"] is not None
                or row["current_preset_revision"] > reference["revision"]
            ):
                ref_id = reference["id"]
                key = (row["id"], "preset", ref_id)
                if key not in noticed_refs:
                    noticed_refs.add(key)
                    notices.append((row["name"], row["id"], {
                        "module": row["name"], "kind": "preset", "id": ref_id,
                        "name": row["preset_name"] or "",
                    }))

        for profile_ref in profile_refs_by_module[row["id"]]:
            info = profile_info.get(profile_ref["id"])
            if info is None or not (
                info["deleted"] or info["current_revision"] > profile_ref["revision"]
            ):
                continue
            ref_id = profile_ref["id"]
            key = (row["id"], "profile", ref_id)
            if key not in noticed_refs:
                noticed_refs.add(key)
                notices.append((row["name"], row["id"], {
                    "module": row["name"], "kind": "profile", "id": ref_id, "name": info["name"],
                }))
    return [
        notice for _, _, notice in sorted(
            notices,
            key=lambda item: (
                item[0], item[1], 0 if item[2]["kind"] == "preset" else 1, item[2]["name"], item[2]["id"],
            ),
        )
    ]
