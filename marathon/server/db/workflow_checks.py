"""Read module setting issues and revision notices from workflow graphs."""

# IMPORTS
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from sqlalchemy import bindparam, text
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


def _unavailable_entry_ids(
    connection: Connection,
    user: AuthUser | None,
    preset_ids: Iterable[str],
    profile_ids: Iterable[str],
) -> dict[str, set[str]]:
    """Return active entry IDs that a non-admin user cannot use."""
    unavailable = {"preset": set(), "profile": set()}
    if user is None or user.is_admin:
        return unavailable

    for object_type, table, entry_ids in (
        ("preset", "presets", preset_ids), ("profile", "profiles", profile_ids),
    ):
        ids = list(dict.fromkeys(entry_ids))
        if not ids:
            continue
        rows = connection.execute(
            text(
                f"SELECT entry.id FROM {table} AS entry "
                "WHERE entry.id IN :entry_ids AND entry.deleted_at IS NULL "
                "AND entry.owner_user_id IS DISTINCT FROM :user_id "
                "AND NOT EXISTS (SELECT 1 FROM object_shares AS share "
                "WHERE share.object_type = :object_type AND share.object_id = entry.id "
                "AND (share.user_id = :user_id OR share.user_id IS NULL))"
            ).bindparams(bindparam("entry_ids", expanding=True)),
            {"entry_ids": ids, "user_id": user.id, "object_type": object_type},
        ).scalars()
        unavailable[object_type].update(rows)
    return unavailable


def module_notices(
    connection: Connection,
    modules: Iterable[Mapping[str, Any]],
    user: AuthUser | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return stale, deleted, or unavailable preset and profile references."""
    module_rows = list(modules)
    notices_by_module = {module["id"]: [] for module in module_rows}
    if not module_rows:
        return notices_by_module

    filter_hidden = user is not None and not user.is_admin
    settings_by_module: dict[str, Mapping[str, Any]] = {}
    module_types_by_module: dict[str, Any] = {}
    preset_refs: dict[str, Mapping[str, Any]] = {}
    preset_ids: list[str] = []
    for module in module_rows:
        module_id = module["id"]
        module_type = catalog_module(module["type_id"])
        if module_type is None:
            continue
        module_types_by_module[module_id] = module_type
        settings = module.get("settings")
        if not isinstance(settings, Mapping):
            settings = {}
        settings_by_module[module_id] = settings
        reference = settings.get("_preset")
        if (
            isinstance(reference, Mapping)
            and isinstance(reference.get("id"), str)
            and reference["id"]
            and isinstance(reference.get("revision"), int)
            and not isinstance(reference["revision"], bool)
            and reference["revision"] >= 1
        ):
            preset_refs[module_id] = reference
            preset_ids.append(reference["id"])

    preset_info: dict[str, dict[str, Any]] = {}
    unique_preset_ids = list(dict.fromkeys(preset_ids))
    if unique_preset_ids:
        query = text(
            "SELECT preset.id, preset.name, preset.revision AS current_revision, preset.deleted_at, "
            "revision.revision AS found_revision, revision.hidden_keys "
            "FROM presets AS preset "
            "LEFT JOIN preset_revisions AS revision ON revision.preset_id = preset.id "
            "WHERE preset.id IN :preset_ids"
        ).bindparams(bindparam("preset_ids", expanding=True))
        for row in connection.execute(query, {"preset_ids": unique_preset_ids}).mappings():
            record = preset_info.setdefault(row["id"], {
                "name": row["name"] or "",
                "current_revision": row["current_revision"],
                "deleted_at": row["deleted_at"],
                "revisions": {},
            })
            if row["found_revision"] is not None:
                record["revisions"][row["found_revision"]] = row["hidden_keys"]

    profile_refs_by_module: dict[str, list[dict[str, Any]]] = {}
    all_profile_ids: list[str] = []
    for module in module_rows:
        module_id = module["id"]
        module_type = module_types_by_module.get(module_id)
        if module_type is None:
            continue
        settings = settings_by_module[module_id]
        reference = preset_refs.get(module_id)
        preset_record = preset_info.get(reference["id"]) if reference is not None else None
        hidden_keys: set[str] = set()
        if (
            filter_hidden
            and preset_record is not None
            and reference["revision"] in preset_record["revisions"]
        ):
            stored_hidden_keys = preset_record["revisions"][reference["revision"]]
            if isinstance(stored_hidden_keys, (list, tuple, set)):
                hidden_keys = {key for key in stored_hidden_keys if isinstance(key, str)}

        refs: list[dict[str, Any]] = []
        settings_schema = module_type.MODULE.get("settings", [])
        for setting in settings_schema:
            if not isinstance(setting, Mapping):
                continue
            setting_key = setting.get("key")
            if (
                not isinstance(setting_key, str)
                or not setting_key
                or filter_hidden and setting_key in hidden_keys
            ):
                continue
            refs.extend(module_profile_refs(module["type_id"], {setting_key: settings.get(setting_key)}))
        profile_refs_by_module[module_id] = refs
        all_profile_ids.extend(ref["id"] for ref in refs)

    profile_info = profile_reference_info(connection, all_profile_ids)
    unavailable_ids = _unavailable_entry_ids(connection, user, unique_preset_ids, all_profile_ids)

    for module in module_rows:
        module_id = module["id"]
        if module_types_by_module.get(module_id) is None:
            continue
        reference = preset_refs.get(module_id)
        preset_record = preset_info.get(reference["id"]) if reference is not None else None
        if reference is not None:
            current_revision = preset_record["current_revision"] if preset_record is not None else None
            deleted = (
                preset_record is None
                or preset_record["deleted_at"] is not None
                or reference["revision"] not in preset_record["revisions"]
            )
            unavailable = not deleted and reference["id"] in unavailable_ids["preset"]
            changed = isinstance(current_revision, int) and current_revision > reference["revision"]
            if deleted or unavailable or changed:
                notices_by_module[module_id].append({
                    "kind": "preset",
                    "id": reference["id"],
                    "name": preset_record["name"] if preset_record is not None else "",
                    "current_revision": None if deleted or unavailable else current_revision,
                    "deleted": deleted,
                    "unavailable": unavailable,
                })

        refs = profile_refs_by_module.get(module_id, [])
        revisions_by_profile: dict[str, list[int]] = {}
        for ref in refs:
            revisions_by_profile.setdefault(ref["id"], []).append(ref["revision"])
        for profile_id, revisions in revisions_by_profile.items():
            info = profile_info.get(profile_id)
            if info is None:
                continue
            deleted = bool(info["deleted"])
            current_revision = info["current_revision"]
            unavailable = not deleted and profile_id in unavailable_ids["profile"]
            changed = (
                not deleted
                and isinstance(current_revision, int)
                and any(revision < current_revision for revision in revisions)
            )
            if not deleted and not unavailable and not changed:
                continue
            notices_by_module[module_id].append({
                "kind": "profile",
                "id": profile_id,
                "name": info["name"] or "",
                "current_revision": None if deleted or unavailable else current_revision,
                "deleted": deleted,
                "unavailable": unavailable,
            })

    return notices_by_module



def workflow_notices(
    connection: Connection, workflow_id: str, user: AuthUser | None = None,
) -> list[dict[str, Any]]:
    """Return notices for the current version in stable module and notice order."""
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
    ).mappings().all()
    modules = [dict(row) for row in rows]
    if not modules:
        return []
    notices_by_module = module_notices(connection, modules, user)
    notices = [
        (module["name"], module["id"], {
            "module": module["name"],
            "kind": notice["kind"],
            "id": notice["id"],
            "name": notice["name"],
            "current_revision": notice["current_revision"],
            "deleted": notice["deleted"],
            "unavailable": notice["unavailable"],
        })
        for module in modules
        for notice in notices_by_module[module["id"]]
    ]
    return [
        notice for _, _, notice in sorted(
            notices,
            key=lambda item: (
                item[0], item[1], 0 if item[2]["kind"] == "preset" else 1, item[2]["name"], item[2]["id"],
            ),
        )
    ]
