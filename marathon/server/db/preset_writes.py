"""Transactional reads and writes for presets."""

# IMPORTS
from collections.abc import Mapping, Sequence
from inspect import signature
import json
from types import ModuleType
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.modules import catalog_module, validate_module_profile_refs
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.object_access import object_access_map, share_level
from marathon.server.db.profile_writes import profile_lookup


# CONFIG
app_name = "marathon-preset-writes"
app_version = "1.0"


# EXCEPTIONS
class PresetValidationError(ValueError):
    """Raised when preset metadata violates the API contract."""


class PresetNotFound(LookupError):
    """Raised when a preset or visible preset revision does not exist."""


class PresetForbidden(PermissionError):
    """Raised when the user cannot manage presets."""


class PresetConflict(HTTPException):
    """Raised when a preset action conflicts with another active object."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=409, detail=detail)

    def __str__(self) -> str:
        return str(self.detail)


# FUNC
def _require_admin(user: AuthUser) -> None:
    """Require administrator rights for preset restoration."""
    if not user.is_admin:
        raise PresetForbidden("Nur für Admins")


def _validate_metadata(name: str, description: str) -> tuple[str, str]:
    """Trim and validate preset name and description in contract order."""
    cleaned_name = name.strip()
    cleaned_description = description
    if not cleaned_name:
        raise PresetValidationError("Name fehlt")
    if len(cleaned_name) > 100:
        raise PresetValidationError("Name ist zu lang (max. 100 Zeichen)")
    if len(cleaned_description) > 2000:
        raise PresetValidationError("Beschreibung ist zu lang (max. 2000 Zeichen)")
    return cleaned_name, cleaned_description


def _lock_preset_display_names(connection: Connection) -> None:
    """Serialize preset name checks and writes across the workspace."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    connection.execute(text("SELECT pg_advisory_xact_lock(842672415)"))


def _display_name_taken(
    connection: Connection,
    name: str,
    preset_id: str | None = None,
) -> bool:
    """Check a trimmed, case-folded display name against active presets."""
    name_key = name.strip().casefold()
    rows = connection.execute(text(
        "SELECT preset.id, preset.name FROM presets AS preset "
        "WHERE preset.deleted_at IS NULL"
    )).mappings()
    return any(
        row["id"] != preset_id and row["name"].strip().casefold() == name_key
        for row in rows
    )


def _validate_display_name(
    connection: Connection,
    name: str,
    preset_id: str | None = None,
) -> None:
    """Reject a display name already used by an active preset."""
    if _display_name_taken(connection, name, preset_id):
        raise PresetValidationError(f"Name bereits vergeben: {name}")


def _module_descriptor(connection: Connection, module_type_id: str) -> tuple[ModuleType, str]:
    """Return a known module descriptor and its persisted display name."""
    module = catalog_module(module_type_id)
    row = connection.execute(
        text("SELECT name FROM module_types WHERE id = :module_type_id"),
        {"module_type_id": module_type_id},
    ).mappings().one_or_none()
    if module is None or row is None:
        raise PresetValidationError(f"Unbekannter Baustein: {module_type_id}")
    return module, row["name"]


def _is_blank_required_value(value: Any) -> bool:
    if isinstance(value, str):
        return not value.strip()
    return value is None or (isinstance(value, list) and not value)


def _is_empty_setting_value(value: Any) -> bool:
    """Return whether a legacy setting value is absent or an empty JSON value."""
    return _is_blank_required_value(value) or (isinstance(value, Mapping) and not value)


def _has_empty_required_value(spec: Mapping[str, Any], value: Any) -> bool:
    def is_blank(field: Mapping[str, Any], item: Any) -> bool:
        if field.get("type") == "path" and isinstance(item, Mapping):
            item = item.get("path")
        return _is_blank_required_value(item)

    if spec.get("required") is True and is_blank(spec, value):
        return True
    if spec.get("type") != "rows" or not isinstance(value, list):
        return False
    required_columns = [column for column in spec.get("columns", []) if column.get("required") is True]
    return any(
        is_blank(column, row.get(column["key"]))
        for row in value if isinstance(row, Mapping)
        for column in required_columns
    )


def _normalize_module_values(
    connection: Connection,
    module: ModuleType,
    settings: Mapping[str, Any] | None,
    locked_keys: Sequence[str] | None,
    hidden_keys: Sequence[str] | None,
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Validate module values and return full settings and ordered key lists."""
    setting_specs = module.MODULE["settings"]
    setting_order = [spec["key"] for spec in setting_specs]
    known_keys = set(setting_order)
    supplied_settings = settings or {}
    supplied_locks = locked_keys or []
    supplied_hidden = hidden_keys or []

    complete_settings = {spec["key"]: spec.get("default") for spec in setting_specs}
    complete_settings.update(supplied_settings)
    labels = {spec["key"]: spec.get("label", spec["key"]) for spec in setting_specs}
    requested_locks = set(supplied_locks)
    requested_hidden = set(supplied_hidden)
    restricted_keys = requested_locks | requested_hidden
    for spec in setting_specs:
        key = spec["key"]
        if key in restricted_keys and _has_empty_required_value(spec, complete_settings[key]):
            raise PresetValidationError(f"{labels[key]}: Sperren und Ausblenden nur mit Wert")

    for key in supplied_settings:
        if key not in known_keys:
            raise PresetValidationError(f"Unbekannte Einstellung: {key}")

    validator = getattr(module, "validate_settings", None)
    if validator is not None:
        supports_allow_empty = "allow_empty" in signature(validator).parameters
        errors = validator(complete_settings, allow_empty=True) if supports_allow_empty else validator(complete_settings)
        if isinstance(errors, Mapping) and errors:
            for key in setting_order:
                if key in errors and (supports_allow_empty or not _is_empty_setting_value(supplied_settings.get(key))):
                    raise PresetValidationError(f"{labels[key]}: {errors[key]}")

    for key in (*supplied_locks, *supplied_hidden):
        if key != "_preset" and key not in known_keys:
            raise PresetValidationError(f"Unbekannte Einstellung: {key}")

    profile_errors = validate_module_profile_refs(module.MODULE["id"], complete_settings, profile_lookup(connection))
    if profile_errors:
        for key in setting_order:
            if key in profile_errors and not _is_empty_setting_value(supplied_settings.get(key)):
                raise PresetValidationError(f"{labels[key]}: {profile_errors[key]}")

    rule_order = ["_preset", *setting_order]
    ordered_locks = [key for key in rule_order if key in requested_locks]
    ordered_hidden = [key for key in rule_order if key in requested_hidden]
    return complete_settings, ordered_locks, ordered_hidden


def _visible_settings(
    user: AuthUser, preset: Mapping[str, Any], values: Mapping[str, Any],
) -> Mapping[str, Any]:
    if user.is_admin:
        return values["settings"]
    hidden_keys = preset["base_hidden_keys"] if preset["owner_id"] == user.id else values["hidden_keys"]
    return {key: value for key, value in values["settings"].items() if key not in hidden_keys}


def _preset_entry(
    user: AuthUser, row: Mapping[str, Any], effective_access: str | None = None,
) -> dict[str, Any]:
    """Convert a visible database row into the public preset representation."""
    is_owner = row["owner_id"] == user.id
    can_derive = user.is_admin or is_owner or row["is_standard"] or effective_access == "reshare"
    can_share = user.is_admin or (is_owner and not row["share_blocked"]) or effective_access == "reshare"
    owner = None
    if row["owner_id"] is not None:
        owner = {
            "id": row["owner_id"],
            "email": row["owner_email"],
            "display_name": row["owner_display_name"],
        }
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "owner": owner,
        "updated_at": row["updated_at"].isoformat(),
        "module_type_id": row["module_type_id"],
        "module_type_name": row["module_type_name"],
        "revision": row["revision"],
        "settings": _visible_settings(user, row, row),
        "locked_keys": row["locked_keys"],
        "hidden_keys": row["hidden_keys"],
        "base_locked_keys": row["base_locked_keys"],
        "base_hidden_keys": row["base_hidden_keys"],
        "share_blocked": row["share_blocked"],
        "is_standard": row["is_standard"],
        "can_edit": user.is_admin or (is_owner and not row["is_standard"]),
        "can_derive": can_derive,
        "can_share": can_share,
    }


def _preset_rows(
    connection: Connection,
    user: AuthUser,
    module_type_id: str | None = None,
    preset_id: str | None = None,
    include_hidden: bool = False,
    lock: bool = False,
) -> list[dict[str, Any]]:
    """Load active presets, optionally applying visibility and row locking."""
    conditions = ["preset.deleted_at IS NULL"]
    parameters: dict[str, Any] = {}
    if module_type_id is not None:
        conditions.append("preset.module_type_id = :module_type_id")
        parameters["module_type_id"] = module_type_id
    if preset_id is not None:
        conditions.append("preset.id = :preset_id")
        parameters["preset_id"] = preset_id
    if not user.is_admin and not include_hidden:
        conditions.extend((
            "preset.module_type_id IS NOT NULL",
            "(preset.owner_user_id = :owner_user_id OR EXISTS ("
            "SELECT 1 FROM object_shares AS share WHERE share.object_type = 'preset' "
            "AND share.object_id = preset.id AND share.access IN ('use', 'reshare') "
            "AND (share.user_id = :owner_user_id OR share.user_id IS NULL)))",
        ))
        parameters["owner_user_id"] = user.id
    where_clause = f"WHERE {' AND '.join(conditions)}"
    lock_clause = "FOR UPDATE OF preset" if lock else ""
    rows = connection.execute(
        text(
            "SELECT preset.id, preset.name, preset.description, preset.updated_at, "
            "preset.module_type_id, module_type.name AS module_type_name, preset.revision, "
            "preset.settings, preset.locked_keys, preset.hidden_keys, preset.is_standard, "
            "preset.base_locked_keys, preset.base_hidden_keys, preset.share_blocked, "
            "owner.id AS owner_id, owner.email AS owner_email, owner.display_name AS owner_display_name "
            "FROM presets AS preset "
            "LEFT JOIN users AS owner ON owner.id = preset.owner_user_id "
            "LEFT JOIN module_types AS module_type ON module_type.id = preset.module_type_id "
            f"{where_clause} ORDER BY preset.name, preset.id {lock_clause}"
        ),
        parameters,
    ).mappings()
    return [dict(row) for row in rows]


def _preset_entries(
    connection: Connection, user: AuthUser, rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Convert rows with one batched lookup of effective share levels."""
    access_by_id = object_access_map(connection, user, "preset", (row["id"] for row in rows))
    return [_preset_entry(user, row, access_by_id[row["id"]]) for row in rows]


def list_presets(
    connection: Connection,
    user: AuthUser,
    module_type_id: str | None = None,
) -> list[dict[str, Any]]:
    """List active visible presets in the documented per-module order."""
    entries = _preset_entries(connection, user, _preset_rows(connection, user, module_type_id))
    return sorted(
        entries,
        key=lambda entry: (
            entry["module_type_id"] or "",
            not entry["is_standard"],
            entry["name"].casefold(),
            entry["id"],
        ),
    )


def _standard_exists(connection: Connection, module_type_id: str) -> bool:
    """Return whether a module already has an active standard preset."""
    return connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM presets WHERE module_type_id = :module_type_id "
            "AND is_standard AND deleted_at IS NULL)"
        ),
        {"module_type_id": module_type_id},
    ).scalar_one()


def _get_base_preset(
    connection: Connection, user: AuthUser, module_type_id: str | None, base_preset_id: str | None,
) -> dict[str, Any] | None:
    if base_preset_id is None:
        if not user.is_admin:
            raise PresetValidationError("Basis-Preset fehlt")
        return None
    if module_type_id is None:
        raise PresetValidationError("Basis-Preset nicht verfügbar")
    rows = _preset_rows(connection, user, module_type_id=module_type_id, preset_id=base_preset_id)
    if not rows:
        raise PresetValidationError("Basis-Preset nicht verfügbar")
    return rows[0]


def create_preset(
    connection: Connection,
    user: AuthUser,
    name: str,
    description: str,
    module_type_id: str | None = None,
    settings: Mapping[str, Any] | None = None,
    locked_keys: Sequence[str] | None = None,
    hidden_keys: Sequence[str] | None = None,
    *,
    base_preset_id: str | None = None,
) -> dict[str, Any]:
    """Create a preset and its first immutable revision in the current transaction."""
    base = _get_base_preset(connection, user, module_type_id, base_preset_id)
    base_access = None
    owns_base = False
    if base is not None and not user.is_admin:
        owns_base = base["owner_id"] == user.id
        base_access = share_level(connection, user, "preset", base["id"])
        if not owns_base and not base["is_standard"] and base_access != "reshare":
            raise PresetForbidden("Aus diesem Preset darf kein neues Preset angelegt werden")
    cleaned_name, cleaned_description = _validate_metadata(name, description)
    if module_type_id is None:
        raise PresetValidationError("Baustein fehlt")

    descriptor, module_type_name = _module_descriptor(connection, module_type_id)
    owner_id = None if user.is_admin else user.id
    base_locked_keys, base_hidden_keys = [], []
    share_blocked = False
    if base is not None:
        protected_keys = set(base["locked_keys"]) | set(base["hidden_keys"])
        settings = {**base["settings"], **{key: value for key, value in (settings or {}).items() if key not in protected_keys}}
        locked_keys = [*(locked_keys or []), *base["locked_keys"]]
        hidden_keys = [*(hidden_keys or []), *base["hidden_keys"]]
        share_blocked = base["share_blocked"]
        if not user.is_admin:
            base_locked_keys = base["base_locked_keys"] if owns_base else base["locked_keys"]
            base_hidden_keys = base["base_hidden_keys"] if owns_base else base["hidden_keys"]
            share_blocked = share_blocked or (not owns_base and base_access != "reshare")

    complete_settings, ordered_locks, ordered_hidden = _normalize_module_values(
        connection, descriptor, settings, locked_keys, hidden_keys,
    )
    _lock_preset_display_names(connection)
    _validate_display_name(connection, cleaned_name)

    preset_id = "ps-" + uuid4().hex[:12]
    row = connection.execute(
        text(
            "INSERT INTO presets "
            "(id, name, description, owner_user_id, module_type_id, settings, locked_keys, hidden_keys, "
            "base_locked_keys, base_hidden_keys, share_blocked, revision) "
            "VALUES (:id, :name, :description, :owner_id, :module_type_id, CAST(:settings AS jsonb), "
            "CAST(:locked_keys AS jsonb), CAST(:hidden_keys AS jsonb), "
            "CAST(:base_locked_keys AS jsonb), CAST(:base_hidden_keys AS jsonb), :share_blocked, 1) "
            "RETURNING id, name, description, updated_at, module_type_id, revision, settings, locked_keys, "
            "hidden_keys, is_standard, base_locked_keys, base_hidden_keys, share_blocked"
        ),
        {
            "id": preset_id,
            "name": cleaned_name,
            "description": cleaned_description,
            "module_type_id": module_type_id,
            "owner_id": owner_id,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
            "hidden_keys": json.dumps(ordered_hidden),
            "base_locked_keys": json.dumps(base_locked_keys),
            "base_hidden_keys": json.dumps(base_hidden_keys),
            "share_blocked": share_blocked,
        },
    ).mappings().one()
    connection.execute(
        text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys, hidden_keys) "
            "VALUES (:preset_id, 1, CAST(:settings AS jsonb), CAST(:locked_keys AS jsonb), CAST(:hidden_keys AS jsonb))"
        ),
        {
            "preset_id": preset_id,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
            "hidden_keys": json.dumps(ordered_hidden),
        },
    )
    return _preset_entry(user, {
        **dict(row),
        "module_type_name": module_type_name,
        "owner_id": owner_id,
        "owner_email": user.email,
        "owner_display_name": user.display_name,
    })


def _update_current_workflow_modules(
    connection: Connection,
    preset_id: str,
    name: str,
    description: str,
) -> None:
    """Update current graph modules carrying a preset without creating a version."""
    connection.execute(
        text(
            "SELECT workflow.id FROM workflows AS workflow "
            "JOIN workflow_modules AS module ON module.workflow_id = workflow.id "
            "AND module.version = workflow.current_version "
            "WHERE module.settings->'_preset'->>'id' = :preset_id FOR UPDATE OF workflow"
        ),
        {"preset_id": preset_id},
    ).scalars().all()
    updated_modules = connection.execute(
        text(
            "UPDATE workflow_modules AS module SET name = :name, description = :description "
            "FROM workflows AS workflow WHERE workflow.id = module.workflow_id "
            "AND workflow.current_version = module.version "
            "AND module.settings->'_preset'->>'id' = :preset_id"
        ),
        {"name": name, "description": description, "preset_id": preset_id},
    )
    if updated_modules.rowcount:
        connection.execute(text("SELECT pg_notify('marathon_changes', 'workflows')"))


def _get_editable_preset(connection: Connection, user: AuthUser, preset_id: str) -> dict[str, Any]:
    rows = _preset_rows(connection, user, preset_id=preset_id, lock=True)
    if not rows:
        raise PresetNotFound("Preset nicht gefunden")
    row = rows[0]
    if not user.is_admin:
        if row["is_standard"]:
            raise PresetForbidden("Nur für Admins")
        if row["owner_id"] != user.id:
            raise PresetForbidden("Keine Berechtigung für dieses Preset")
    return row


def _preserve_inherited_values(
    row: Mapping[str, Any], settings: Mapping[str, Any], locked_keys: Sequence[str], hidden_keys: Sequence[str],
) -> dict[str, Any]:
    inherited_locks, inherited_hidden = row["base_locked_keys"], row["base_hidden_keys"]
    for inherited, requested in ((inherited_locks, locked_keys), (inherited_hidden, hidden_keys)):
        missing = next((key for key in inherited if key not in requested), None)
        if missing is not None:
            module = catalog_module(row["module_type_id"])
            specs = module.MODULE["settings"] if module else []
            label = "Preset" if missing == "_preset" else next(
                (spec.get("label", missing) for spec in specs if spec["key"] == missing), missing,
            )
            raise PresetValidationError(f"{label}: geerbte Sperre lässt sich nicht lösen")
    inherited_keys = set(inherited_locks) | set(inherited_hidden)
    return {
        **{key: value for key, value in settings.items() if key not in inherited_keys},
        **{key: value for key, value in row["settings"].items() if key in inherited_keys},
    }


def update_preset(
    connection: Connection,
    user: AuthUser,
    preset_id: str,
    name: str,
    description: str,
    settings: Mapping[str, Any],
    locked_keys: Sequence[str],
    hidden_keys: Sequence[str] | None = None,
    module_type_id: str | None = None,
) -> dict[str, Any]:
    """Update a preset and append its next immutable revision."""
    if user.is_admin:
        cleaned_name, cleaned_description = _validate_metadata(name, description)
    _lock_preset_display_names(connection)
    row = _get_editable_preset(connection, user, preset_id)
    if not user.is_admin:
        settings = _preserve_inherited_values(row, settings, locked_keys, hidden_keys or [])
        cleaned_name, cleaned_description = _validate_metadata(name, description)

    current_module_type_id = row["module_type_id"]
    requested_module_type_id = current_module_type_id if module_type_id is None else module_type_id
    descriptor = None
    module_type_name = row["module_type_name"]
    if requested_module_type_id is not None:
        descriptor, module_type_name = _module_descriptor(connection, requested_module_type_id)
    if requested_module_type_id != current_module_type_id:
        raise PresetValidationError("Baustein eines Presets lässt sich nicht ändern")

    if descriptor is None:
        if settings or locked_keys or hidden_keys:
            raise PresetValidationError("Einstellungen brauchen einen Baustein")
        complete_settings, ordered_locks, ordered_hidden = {}, [], []
    else:
        complete_settings, ordered_locks, ordered_hidden = _normalize_module_values(
            connection, descriptor, settings, locked_keys, hidden_keys,
        )

    base_locked_keys = [key for key in row["base_locked_keys"] if key in ordered_locks]
    base_hidden_keys = [key for key in row["base_hidden_keys"] if key in ordered_hidden]
    display_name = cleaned_name
    _validate_display_name(connection, display_name, preset_id)
    revision = row["revision"] + 1
    updated = connection.execute(
        text(
            "UPDATE presets SET name = :name, description = :description, settings = CAST(:settings AS jsonb), "
            "locked_keys = CAST(:locked_keys AS jsonb), hidden_keys = CAST(:hidden_keys AS jsonb), "
            "base_locked_keys = CAST(:base_locked_keys AS jsonb), base_hidden_keys = CAST(:base_hidden_keys AS jsonb), "
            "revision = :revision, updated_at = now() WHERE id = :preset_id "
            "RETURNING id, name, description, updated_at, module_type_id, revision, settings, locked_keys, "
            "hidden_keys, is_standard, base_locked_keys, base_hidden_keys, share_blocked"
        ),
        {
            "preset_id": preset_id,
            "name": cleaned_name,
            "description": cleaned_description,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
            "hidden_keys": json.dumps(ordered_hidden),
            "base_locked_keys": json.dumps(base_locked_keys),
            "base_hidden_keys": json.dumps(base_hidden_keys),
            "revision": revision,
        },
    ).mappings().one()
    connection.execute(
        text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys, hidden_keys) "
            "VALUES (:preset_id, :revision, CAST(:settings AS jsonb), CAST(:locked_keys AS jsonb), "
            "CAST(:hidden_keys AS jsonb))"
        ),
        {
            "preset_id": preset_id,
            "revision": revision,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
            "hidden_keys": json.dumps(ordered_hidden),
        },
    )
    if cleaned_name != row["name"] or cleaned_description != row["description"]:
        _update_current_workflow_modules(connection, preset_id, display_name, cleaned_description)
    return _preset_entry(user, {
        **dict(updated),
        "module_type_name": module_type_name,
        "owner_id": row["owner_id"],
        "owner_email": row["owner_email"],
        "owner_display_name": row["owner_display_name"],
    })


def delete_preset(connection: Connection, user: AuthUser, preset_id: str) -> None:
    """Move an active preset to the trash without removing its revisions."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    row = _get_editable_preset(connection, user, preset_id)
    if row["is_standard"]:
        raise PresetConflict("Standard-Presets lassen sich nicht löschen")
    connection.execute(
        text("UPDATE presets SET deleted_at = now(), updated_at = now() WHERE id = :preset_id"),
        {"preset_id": preset_id},
    )


def _has_workflow_reference(connection: Connection, user: AuthUser, preset_id: str) -> bool:
    """Return whether a readable workflow's current graph contains the preset."""
    return connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM workflow_modules AS module "
            "JOIN workflows AS workflow ON workflow.id = module.workflow_id "
            "AND workflow.current_version = module.version "
            "WHERE workflow.deleted_at IS NULL AND module.settings->'_preset'->>'id' = :preset_id "
            "AND (workflow.owner_user_id = :user_id OR EXISTS ("
            "SELECT 1 FROM object_shares AS share WHERE share.object_type = 'workflow' "
            "AND share.object_id = workflow.id AND share.access IN ('view', 'use', 'edit') "
            "AND (share.user_id = :user_id OR share.user_id IS NULL))))"
        ),
        {"preset_id": preset_id, "user_id": user.id},
    ).scalar_one()


def get_preset_revision(
    connection: Connection,
    user: AuthUser,
    preset_id: str,
    revision: int,
) -> dict[str, Any]:
    """Return one authorized immutable preset revision."""
    rows = _preset_rows(connection, user, preset_id=preset_id, include_hidden=True)
    if not rows:
        raise PresetNotFound("Preset nicht gefunden")
    preset = rows[0]
    is_visible = user.is_admin or (
        preset["module_type_id"] is not None
        and (
            preset["owner_id"] == user.id
            or connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM object_shares WHERE object_type = 'preset' "
                    "AND object_id = :preset_id AND access = 'use' "
                    "AND (user_id = :user_id OR user_id IS NULL))"
                ),
                {"preset_id": preset_id, "user_id": user.id},
            ).scalar_one()
            or _has_workflow_reference(connection, user, preset_id)
        )
    )
    if not is_visible:
        raise PresetNotFound("Preset nicht gefunden")

    history = connection.execute(
        text(
            "SELECT revision, settings, locked_keys, hidden_keys FROM preset_revisions "
            "WHERE preset_id = :preset_id AND revision = :revision"
        ),
        {"preset_id": preset_id, "revision": revision},
    ).mappings().one_or_none()
    if history is None:
        raise PresetNotFound("Preset-Stand nicht gefunden")
    return {
        "preset_id": preset_id,
        "revision": history["revision"],
        "settings": _visible_settings(user, preset, history),
        "locked_keys": history["locked_keys"],
        "hidden_keys": history["hidden_keys"],
    }
