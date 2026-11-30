"""Database write operations for retaining and restoring deleted workflows and macros."""

# IMPORTS
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from marathon.server.auth.sessions import AuthUser
from marathon.server.db.object_access import delete_object_access, log_intervention, owner_display
from marathon.server.db.workflow_writes import _lock_workflow_names
from marathon.server.engine.jobs import request_pause


# CONFIG
app_name = "marathon-trash-writes"
app_version = "1.0"
trash_retention_days = 30


# FUNC
def trash_workflow(connection: Connection, workflow_id: str, now: datetime) -> bool:
    """Move an existing workflow into trash, stopping it first when active."""
    workflow = connection.execute(
        text("SELECT active FROM workflows WHERE id = :id AND deleted_at IS NULL FOR UPDATE"),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if workflow is None:
        return False

    if workflow["active"]:
        request_pause(connection, workflow_id, now)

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
    """List restorable workflows and macros, newest deletions first."""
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
    macros = connection.execute(
        text(
            "SELECT macro.id, version.definition->>'name' AS name, macro.archived_at AS deleted_at, "
            "owner.id AS owner_id, owner.email AS owner_email, owner.display_name AS owner_display_name "
            "FROM macros AS macro "
            "JOIN macro_versions AS version "
            "ON version.macro_id = macro.id AND version.version = macro.current_version "
            "LEFT JOIN users AS owner ON owner.id = macro.owner_user_id "
            "WHERE macro.archived_at > :cutoff"
        ),
        {"cutoff": cutoff},
    ).mappings()

    entries: list[dict[str, Any]] = []
    for object_type, rows in (("workflow", workflows), ("macro", macros)):
        for row in rows:
            deleted_at = row["deleted_at"]
            owner = None if row["owner_id"] is None else {
                "id": row["owner_id"],
                "email": row["owner_email"],
                "display_name": row["owner_display_name"],
            }
            entries.append({
                "type": object_type,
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


def restore_macro(
    connection: Connection,
    macro_id: str,
    user: AuthUser,
    now: datetime,
) -> dict[str, str] | None:
    """Restore a macro from the active retention window."""
    cutoff = now - timedelta(days=trash_retention_days)
    macro = connection.execute(
        text(
            "SELECT macro.id, version.definition->>'name' AS name "
            "FROM macros AS macro "
            "JOIN macro_versions AS version "
            "ON version.macro_id = macro.id AND version.version = macro.current_version "
            "WHERE macro.id = :id AND macro.archived_at > :cutoff FOR UPDATE OF macro"
        ),
        {"id": macro_id, "cutoff": cutoff},
    ).mappings().one_or_none()
    if macro is None:
        return None

    connection.execute(
        text("UPDATE macros SET archived_at = NULL, updated_at = now() WHERE id = :id"),
        {"id": macro_id},
    )
    log_intervention(connection, user, "macro", macro_id, "Wiederhergestellt")
    return {"id": macro_id, "name": macro["name"]}


def purge_trash(connection: Connection, now: datetime) -> int:
    """Permanently delete expired workflows and their access records."""
    cutoff = now - timedelta(days=trash_retention_days)
    workflow_ids = list(connection.execute(
        text(
            "SELECT id FROM workflows WHERE deleted_at <= :cutoff "
            "ORDER BY id FOR UPDATE"
        ),
        {"cutoff": cutoff},
    ).scalars())
    if not workflow_ids:
        return 0

    for workflow_id in workflow_ids:
        delete_object_access(connection, "workflow", workflow_id)

    deleted = connection.execute(
        text("DELETE FROM workflows WHERE id IN :ids").bindparams(bindparam("ids", expanding=True)),
        {"ids": workflow_ids},
    )
    return deleted.rowcount
