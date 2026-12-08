"""Transactional reads and writes for presets."""

# IMPORTS
from collections.abc import Mapping, Sequence
import json
from types import ModuleType
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.modules import catalog_module
from marathon.server.auth.sessions import AuthUser


# CONFIG
app_name = "marathon-preset-writes"
app_version = "1.0"


# EXCEPTIONS
class PresetValidationError(ValueError):
    """Raised when preset metadata violates the API contract."""


class PresetNotFound(LookupError):
    """Raised when a preset or visible preset revision does not exist."""


class PresetForbidden(PermissionError):
    """Raised when the user cannot change a preset."""


# FUNC
def _validate_metadata(name: str, description: str) -> tuple[str, str]:
    """Trim and validate preset name and description in contract order."""
    cleaned_name = name.strip()
    cleaned_description = description.strip()
    if not cleaned_name:
        raise PresetValidationError("Name fehlt")
    if len(cleaned_name) > 100:
        raise PresetValidationError("Name ist zu lang (max. 100 Zeichen)")
    if len(cleaned_description) > 2000:
        raise PresetValidationError("Beschreibung ist zu lang (max. 2000 Zeichen)")
    return cleaned_name, cleaned_description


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


def _normalize_module_values(
    module: ModuleType,
    settings: Mapping[str, Any] | None,
    locked_keys: Sequence[str] | None,
    user: AuthUser,
    previous_locked_keys: Sequence[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Validate supplied values and return complete settings and ordered locks."""
    descriptor = module.MODULE
    setting_specs = descriptor["settings"]
    setting_order = [spec["key"] for spec in setting_specs]
    known_keys = set(setting_order)
    supplied_settings = settings or {}
    supplied_locks = locked_keys or []

    for key in supplied_settings:
        if key not in known_keys:
            raise PresetValidationError(f"Unbekannte Einstellung: {key}")

    complete_settings = {spec["key"]: spec.get("default") for spec in setting_specs}
    complete_settings.update(supplied_settings)
    validator = getattr(module, "validate_settings", None)
    if validator is not None:
        errors = validator(complete_settings)
        if isinstance(errors, Mapping) and errors:
            labels = {spec["key"]: spec.get("label", spec["key"]) for spec in setting_specs}
            for key in setting_order:
                if key in errors:
                    raise PresetValidationError(f"{labels[key]}: {errors[key]}")

    for key in supplied_locks:
        if key not in known_keys:
            raise PresetValidationError(f"Unbekannte Einstellung: {key}")
    requested_locks = set(supplied_locks)
    if not user.is_admin:
        if previous_locked_keys is None and requested_locks:
            raise PresetForbidden("Nur Admins dürfen Einstellungen sperren")
        if previous_locked_keys is not None and requested_locks != set(previous_locked_keys):
            raise PresetForbidden("Nur Admins dürfen Einstellungen sperren")
    ordered_locks = [key for key in setting_order if key in requested_locks]
    return complete_settings, ordered_locks


def _preset_entry(row: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a database row into the public preset representation."""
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
        "settings": row["settings"],
        "locked_keys": row["locked_keys"],
    }


def _preset_rows(
    connection: Connection,
    user: AuthUser,
    module_type_id: str | None = None,
    preset_id: str | None = None,
    include_hidden: bool = False,
    lock: bool = False,
) -> list[dict[str, Any]]:
    """Load visible presets, optionally filtering or locking one row."""
    conditions = []
    parameters: dict[str, Any] = {}
    if module_type_id is not None:
        conditions.append("preset.module_type_id = :module_type_id")
        parameters["module_type_id"] = module_type_id
    elif not user.is_admin and not include_hidden:
        conditions.append("preset.owner_user_id = :owner_user_id")
        parameters["owner_user_id"] = user.id
    if preset_id is not None:
        conditions.append("preset.id = :preset_id")
        parameters["preset_id"] = preset_id
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    lock_clause = "FOR UPDATE OF preset" if lock else ""
    rows = connection.execute(
        text(
            "SELECT preset.id, preset.name, preset.description, preset.updated_at, "
            "preset.module_type_id, module_type.name AS module_type_name, preset.revision, "
            "preset.settings, preset.locked_keys, owner.id AS owner_id, owner.email AS owner_email, "
            "owner.display_name AS owner_display_name "
            "FROM presets AS preset "
            "LEFT JOIN users AS owner ON owner.id = preset.owner_user_id "
            "LEFT JOIN module_types AS module_type ON module_type.id = preset.module_type_id "
            f"{where_clause} ORDER BY preset.name, preset.id {lock_clause}"
        ),
        parameters,
    ).mappings()
    return [dict(row) for row in rows]


def list_presets(
    connection: Connection,
    user: AuthUser,
    module_type_id: str | None = None,
) -> list[dict[str, Any]]:
    """List presets visible to a user, sorted by casefolded name and ID."""
    entries = [_preset_entry(row) for row in _preset_rows(connection, user, module_type_id)]
    return sorted(entries, key=lambda entry: (entry["name"].casefold(), entry["id"]))


def create_preset(
    connection: Connection,
    user: AuthUser,
    name: str,
    description: str,
    module_type_id: str | None = None,
    settings: Mapping[str, Any] | None = None,
    locked_keys: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Create a preset and its first immutable revision in the current transaction."""
    cleaned_name, cleaned_description = _validate_metadata(name, description)
    module_type_name = None
    if module_type_id is not None:
        descriptor, module_type_name = _module_descriptor(connection, module_type_id)
        complete_settings, ordered_locks = _normalize_module_values(
            descriptor, settings, locked_keys, user,
        )
    else:
        if settings or locked_keys:
            raise PresetValidationError("Einstellungen brauchen einen Baustein")
        complete_settings, ordered_locks = {}, []

    preset_id = "ps-" + uuid4().hex[:12]
    owner_user_id = None if user.is_admin else user.id
    row = connection.execute(
        text(
            "INSERT INTO presets "
            "(id, name, description, owner_user_id, module_type_id, settings, locked_keys, revision) "
            "VALUES (:id, :name, :description, :owner_user_id, :module_type_id, "
            "CAST(:settings AS jsonb), CAST(:locked_keys AS jsonb), 1) "
            "RETURNING id, name, description, updated_at, module_type_id, revision, settings, locked_keys"
        ),
        {
            "id": preset_id,
            "name": cleaned_name,
            "description": cleaned_description,
            "owner_user_id": owner_user_id,
            "module_type_id": module_type_id,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
        },
    ).mappings().one()
    connection.execute(
        text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
            "VALUES (:preset_id, 1, CAST(:settings AS jsonb), CAST(:locked_keys AS jsonb))"
        ),
        {
            "preset_id": preset_id,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
        },
    )
    owner = None if owner_user_id is None else {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
    }
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "owner": owner,
        "updated_at": row["updated_at"].isoformat(),
        "module_type_id": row["module_type_id"],
        "module_type_name": module_type_name,
        "revision": row["revision"],
        "settings": row["settings"],
        "locked_keys": row["locked_keys"],
    }


def update_preset(
    connection: Connection,
    user: AuthUser,
    preset_id: str,
    name: str,
    description: str,
    settings: Mapping[str, Any],
    locked_keys: Sequence[str],
    module_type_id: str | None = None,
) -> dict[str, Any]:
    """Update a preset and append its next immutable revision."""
    cleaned_name, cleaned_description = _validate_metadata(name, description)
    rows = _preset_rows(connection, user, preset_id=preset_id, include_hidden=True, lock=True)
    if not rows:
        raise PresetNotFound("Preset nicht gefunden")
    row = rows[0]
    if not user.is_admin and row["owner_id"] != user.id:
        raise PresetForbidden("Nur Besitzer und Admins dürfen dieses Preset ändern")

    current_module_type_id = row["module_type_id"]
    requested_module_type_id = current_module_type_id if module_type_id is None else module_type_id
    descriptor = None
    if requested_module_type_id is not None:
        descriptor, _ = _module_descriptor(connection, requested_module_type_id)
    if requested_module_type_id != current_module_type_id:
        raise PresetValidationError("Baustein eines Presets lässt sich nicht ändern")
    if descriptor is None:
        if settings or locked_keys:
            raise PresetValidationError("Einstellungen brauchen einen Baustein")
        complete_settings, ordered_locks = {}, []
    else:
        complete_settings, ordered_locks = _normalize_module_values(
            descriptor, settings, locked_keys, user, row["locked_keys"],
        )

    revision = row["revision"] + 1
    updated = connection.execute(
        text(
            "UPDATE presets SET name = :name, description = :description, settings = CAST(:settings AS jsonb), "
            "locked_keys = CAST(:locked_keys AS jsonb), revision = :revision, updated_at = now() "
            "WHERE id = :preset_id "
            "RETURNING id, name, description, updated_at, module_type_id, revision, settings, locked_keys"
        ),
        {
            "preset_id": preset_id,
            "name": cleaned_name,
            "description": cleaned_description,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
            "revision": revision,
        },
    ).mappings().one()
    connection.execute(
        text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
            "VALUES (:preset_id, :revision, CAST(:settings AS jsonb), CAST(:locked_keys AS jsonb))"
        ),
        {
            "preset_id": preset_id,
            "revision": revision,
            "settings": json.dumps(complete_settings),
            "locked_keys": json.dumps(ordered_locks),
        },
    )
    owner_data = {
        "owner_id": row["owner_id"],
        "owner_email": row["owner_email"],
        "owner_display_name": row["owner_display_name"],
    }
    return _preset_entry({**dict(updated), "module_type_name": row["module_type_name"], **owner_data})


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
    if (
        preset["module_type_id"] is None
        and not user.is_admin
        and preset["owner_id"] != user.id
    ):
        raise PresetNotFound("Preset nicht gefunden")
    history = connection.execute(
        text(
            "SELECT revision, settings, locked_keys FROM preset_revisions "
            "WHERE preset_id = :preset_id AND revision = :revision"
        ),
        {"preset_id": preset_id, "revision": revision},
    ).mappings().one_or_none()
    if history is None:
        raise PresetNotFound("Preset-Stand nicht gefunden")
    return {
        "preset_id": preset_id,
        "revision": history["revision"],
        "settings": history["settings"],
        "locked_keys": history["locked_keys"],
    }
