"""Database write operations for retaining and restoring deleted workflows."""

# IMPORTS
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.server.auth.sessions import AuthUser
from marathon.server.db.object_access import delete_object_access, log_intervention, owner_display
from marathon.server.db.profile_writes import ProfileConflict, ProfileForbidden, _lock_profile_display_names, _name_taken
from marathon.server.db.preset_writes import (
    PresetConflict,
    _display_name_taken,
    _lock_preset_display_names,
    _require_admin,
)
from marathon.server.db.workflow_writes import _lock_workflow_names
from marathon.server.engine.jobs import stop_workflow


# CONFIG
app_name = "marathon-trash-writes"
app_version = "1.0"
trash_retention_days = 30


# FUNC
def trash_workflow(connection: Connection, workflow_id: str, now: datetime) -> bool:
    """Move an existing workflow into trash after stopping it."""
    workflow = connection.execute(
        text("SELECT id FROM workflows WHERE id = :id AND deleted_at IS NULL FOR UPDATE"),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if workflow is None:
        return False

    if not stop_workflow(connection, workflow_id, now):
        return False

    connection.execute(
        text("DELETE FROM edit_locks WHERE object_type = 'workflow' AND object_id = :id"),
        {"id": workflow_id},
    )
    connection.execute(
        text("UPDATE workflows SET deleted_at = :now, updated_at = now() WHERE id = :id"),
        {"id": workflow_id, "now": now},
    )
    return True


def list_trash(connection: Connection, now: datetime) -> list[dict[str, Any]]:
    """List restorable workflows, newest deletions first."""
    cutoff = now - timedelta(days=trash_retention_days)
    workflows = connection.execute(
        text(
            "SELECT workflow.id, workflow.name, workflow.deleted_at, owner.id AS owner_id, "
            "owner.email AS owner_email, owner.display_name AS owner_display_name "
            "FROM workflows AS workflow "
            "LEFT JOIN users AS owner ON owner.id = workflow.owner_user_id "
            "WHERE workflow.deleted_at > :cutoff"
        ),
        {"cutoff": cutoff},
    ).mappings()

    entries: list[dict[str, Any]] = []
    for row in workflows:
        deleted_at = row["deleted_at"]
        owner = None if row["owner_id"] is None else {
            "id": row["owner_id"],
            "email": row["owner_email"],
            "display_name": row["owner_display_name"],
        }
        entries.append({
            "type": "workflow",
            "id": row["id"],
            "name": row["name"],
            "owner": owner_display(owner),
            "deleted_at": deleted_at.isoformat(),
            "purge_at": (deleted_at + timedelta(days=trash_retention_days)).isoformat(),
            "_sort_at": deleted_at,
        })

    presets = connection.execute(
        text(
            "SELECT preset.id, preset.name, preset.deleted_at, owner.id AS owner_id, "
            "owner.email AS owner_email, owner.display_name AS owner_display_name "
            "FROM presets AS preset LEFT JOIN users AS owner ON owner.id = preset.owner_user_id "
            "WHERE preset.deleted_at > :cutoff"
        ),
        {"cutoff": cutoff},
    ).mappings()
    for row in presets:
        deleted_at = row["deleted_at"]
        owner = None if row["owner_id"] is None else {
            "id": row["owner_id"],
            "email": row["owner_email"],
            "display_name": row["owner_display_name"],
        }
        entries.append({
            "type": "preset",
            "id": row["id"],
            "name": row["name"],
            "owner": owner_display(owner),
            "deleted_at": deleted_at.isoformat(),
            "purge_at": (deleted_at + timedelta(days=trash_retention_days)).isoformat(),
            "_sort_at": deleted_at,
        })

    profiles = connection.execute(
        text(
            "SELECT profile.id, profile.name, profile.deleted_at, owner.id AS owner_id, "
            "owner.email AS owner_email, owner.display_name AS owner_display_name "
            "FROM profiles AS profile LEFT JOIN users AS owner ON owner.id = profile.owner_user_id "
            "WHERE profile.deleted_at > :cutoff"
        ),
        {"cutoff": cutoff},
    ).mappings()
    for row in profiles:
        deleted_at = row["deleted_at"]
        owner = None if row["owner_id"] is None else {
            "id": row["owner_id"],
            "email": row["owner_email"],
            "display_name": row["owner_display_name"],
        }
        entries.append({
            "type": "profile",
            "id": row["id"],
            "name": row["name"],
            "owner": owner_display(owner),
            "deleted_at": deleted_at.isoformat(),
            "purge_at": (deleted_at + timedelta(days=trash_retention_days)).isoformat(),
            "_sort_at": deleted_at,
        })

    entries.sort(key=lambda entry: entry["name"])
    entries.sort(key=lambda entry: entry["_sort_at"], reverse=True)
    for entry in entries:
        del entry["_sort_at"]
    return entries


def restore_workflow(
    connection: Connection,
    workflow_id: str,
    user: AuthUser,
    now: datetime,
) -> dict[str, str] | None:
    """Restore a workflow from the active retention window, renaming conflicts."""
    cutoff = now - timedelta(days=trash_retention_days)
    workflow = connection.execute(
        text("SELECT name FROM workflows WHERE id = :id AND deleted_at > :cutoff FOR UPDATE"),
        {"id": workflow_id, "cutoff": cutoff},
    ).mappings().one_or_none()
    if workflow is None:
        return None

    _lock_workflow_names(connection)
    base_name = workflow["name"]
    taken = connection.execute(
        text(
            "SELECT 1 FROM workflows "
            "WHERE lower(name) = lower(:name) AND deleted_at IS NULL AND id <> :id"
        ),
        {"name": base_name, "id": workflow_id},
    ).scalar_one_or_none()
    name = base_name
    if taken is not None:
        copy_number = 1
        while True:
            suffix = " (wiederhergestellt)" if copy_number == 1 else f" (wiederhergestellt {copy_number})"
            name = f"{base_name[:200 - len(suffix)].rstrip()}{suffix}"
            taken = connection.execute(
                text(
                    "SELECT 1 FROM workflows "
                    "WHERE lower(name) = lower(:name) AND deleted_at IS NULL AND id <> :id"
                ),
                {"name": name, "id": workflow_id},
            ).scalar_one_or_none()
            if taken is None:
                break
            copy_number += 1

    connection.execute(
        text("UPDATE workflows SET deleted_at = NULL, name = :name, updated_at = now() WHERE id = :id"),
        {"id": workflow_id, "name": name},
    )
    log_intervention(connection, user, "workflow", workflow_id, "Wiederhergestellt")
    return {"id": workflow_id, "name": name}


def restore_preset(
    connection: Connection,
    preset_id: str,
    user: AuthUser,
    now: datetime,
) -> dict[str, str] | None:
    """Restore a preset while it remains in its trash retention period."""
    _require_admin(user)
    cutoff = now - timedelta(days=trash_retention_days)
    preset = connection.execute(
        text("SELECT name FROM presets WHERE id = :id AND deleted_at > :cutoff FOR UPDATE"),
        {"id": preset_id, "cutoff": cutoff},
    ).mappings().one_or_none()
    if preset is None:
        return None

    _lock_preset_display_names(connection)
    if _display_name_taken(connection, preset["name"], preset_id):
        raise PresetConflict(f"Name bereits vergeben: {preset['name']}")

    connection.execute(
        text("UPDATE presets SET deleted_at = NULL, updated_at = now() WHERE id = :id"),
        {"id": preset_id},
    )
    return {"id": preset_id, "name": preset["name"]}


def restore_profile(
    connection: Connection,
    profile_id: str,
    user: AuthUser,
    now: datetime,
) -> dict[str, str] | None:
    """Restore a profile during its retention period unless its kind-specific name is taken."""
    cutoff = now - timedelta(days=trash_retention_days)
    profile = connection.execute(
        text(
            "SELECT id, name, kind, owner_user_id FROM profiles "
            "WHERE id = :id AND deleted_at > :cutoff FOR UPDATE"
        ),
        {"id": profile_id, "cutoff": cutoff},
    ).mappings().one_or_none()
    if profile is None:
        return None
    if not user.is_admin and profile["owner_user_id"] != user.id:
        raise ProfileForbidden("Nur für Besitzer oder Admins")

    _lock_profile_display_names(connection)
    if _name_taken(connection, profile["kind"], profile["name"], profile_id):
        raise ProfileConflict(f"Name bereits vergeben: {profile['name']}")
    connection.execute(
        text("UPDATE profiles SET deleted_at = NULL, updated_at = now() WHERE id = :id"),
        {"id": profile_id},
    )
    log_intervention(connection, user, "profile", profile_id, "Wiederhergestellt")
    connection.execute(text("SELECT pg_notify('marathon_changes', 'profiles')"))
    return {"id": profile_id, "name": profile["name"]}


def _delete_trashed_workflow(connection: Connection, workflow_id: str) -> dict[str, str] | None:
    workflow = connection.execute(
        text("SELECT name FROM workflows WHERE id = :id AND deleted_at IS NOT NULL FOR UPDATE"),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if workflow is None:
        return None

    delete_object_access(connection, "workflow", workflow_id)
    deleted_id = connection.execute(
        text("DELETE FROM workflows WHERE id = :id AND deleted_at IS NOT NULL RETURNING id"),
        {"id": workflow_id},
    ).scalar_one_or_none()
    if deleted_id is None:
        return None
    return {"id": workflow_id, "name": workflow["name"]}


def _delete_trashed_preset(connection: Connection, preset_id: str) -> dict[str, str] | None:
    preset = connection.execute(
        text("SELECT name FROM presets WHERE id = :id AND deleted_at IS NOT NULL FOR UPDATE"),
        {"id": preset_id},
    ).mappings().one_or_none()
    if preset is None:
        return None

    delete_object_access(connection, "preset", preset_id)
    deleted_id = connection.execute(
        text("DELETE FROM presets WHERE id = :id AND deleted_at IS NOT NULL RETURNING id"),
        {"id": preset_id},
    ).scalar_one_or_none()
    if deleted_id is None:
        return None
    return {"id": preset_id, "name": preset["name"]}


def _delete_trashed_profile(connection: Connection, profile_id: str) -> dict[str, str] | None:
    profile = connection.execute(
        text("SELECT name FROM profiles WHERE id = :id AND deleted_at IS NOT NULL FOR UPDATE"),
        {"id": profile_id},
    ).mappings().one_or_none()
    if profile is None:
        return None

    delete_object_access(connection, "profile", profile_id)
    deleted_id = connection.execute(
        text("DELETE FROM profiles WHERE id = :id AND deleted_at IS NOT NULL RETURNING id"),
        {"id": profile_id},
    ).scalar_one_or_none()
    if deleted_id is None:
        return None
    connection.execute(text("SELECT pg_notify('marathon_changes', 'profiles')"))
    return {"id": profile_id, "name": profile["name"]}


def purge_trash_item(
    connection: Connection,
    object_type: str,
    object_id: str,
) -> dict[str, str] | None:
    """Permanently delete one workflow or preset already in the trash."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    if object_type == "workflow":
        return _delete_trashed_workflow(connection, object_id)
    if object_type == "preset":
        return _delete_trashed_preset(connection, object_id)
    if object_type == "profile":
        return _delete_trashed_profile(connection, object_id)
    return None


def purge_trash(connection: Connection, now: datetime) -> int:
    """Permanently delete expired workflows and presets with their access records."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    cutoff = now - timedelta(days=trash_retention_days)
    workflow_ids = list(connection.execute(
        text(
            "SELECT id FROM workflows WHERE deleted_at <= :cutoff "
            "ORDER BY id FOR UPDATE"
        ),
        {"cutoff": cutoff},
    ).scalars())
    preset_ids = list(connection.execute(
        text("SELECT id FROM presets WHERE deleted_at <= :cutoff ORDER BY id FOR UPDATE"),
        {"cutoff": cutoff},
    ).scalars())
    profile_ids = list(connection.execute(
        text("SELECT id FROM profiles WHERE deleted_at <= :cutoff ORDER BY id FOR UPDATE"),
        {"cutoff": cutoff},
    ).scalars())

    deleted_workflows = sum(
        purge_trash_item(connection, "workflow", workflow_id) is not None
        for workflow_id in workflow_ids
    )
    deleted_presets = sum(
        purge_trash_item(connection, "preset", preset_id) is not None
        for preset_id in preset_ids
    )
    deleted_profiles = sum(
        purge_trash_item(connection, "profile", profile_id) is not None
        for profile_id in profile_ids
    )
    return deleted_workflows + deleted_presets + deleted_profiles
