"""Database write tests for workflow and macro trash operations."""

# IMPORTS
from datetime import datetime, timedelta, timezone
import json

import pytest
from sqlalchemy import text

from marathon.server.auth.sessions import AuthUser
from marathon.server.db.trash_writes import (
    list_trash,
    purge_trash,
    restore_macro,
    restore_workflow,
    trash_retention_days,
    trash_workflow,
)


# CONFIG
now = datetime(2025, 5, 20, 12, 0, tzinfo=timezone.utc)
admin = AuthUser("admin-test", "admin@test.local", "Test Admin", "admin", "test-session")


# FUNC
def _insert_user(connection, user_id: str = "owner-test", display_name: str = "Test Owner") -> None:
    connection.execute(
        text("INSERT INTO users (id, email, display_name, role) VALUES (:id, :email, :name, 'user')"),
        {"id": user_id, "email": f"{user_id}@test.local", "name": display_name},
    )


def _insert_workflow(connection, workflow_id: str, name: str, *, active: bool = False, owner: str | None = None, deleted_at=None) -> None:
    connection.execute(
        text(
            "INSERT INTO workflows (id, name, active, owner_user_id, deleted_at) "
            "VALUES (:id, :name, :active, :owner, :deleted_at)"
        ),
        {"id": workflow_id, "name": name, "active": active, "owner": owner, "deleted_at": deleted_at},
    )


def _insert_macro(connection, macro_id: str, name: str, *, archived_at, owner: str | None = None) -> None:
    connection.execute(
        text("INSERT INTO macros (id, owner_user_id, current_version, archived_at) VALUES (:id, :owner, 1, :archived_at)"),
        {"id": macro_id, "owner": owner, "archived_at": archived_at},
    )
    connection.execute(
        text("INSERT INTO macro_versions (macro_id, version, definition) VALUES (:id, 1, CAST(:definition AS jsonb))"),
        {"id": macro_id, "definition": json.dumps({"name": name})},
    )


# TESTS
def test_trash_workflow_pauses_removes_lock_and_preserves_shares(db_engine):
    with db_engine.begin() as connection:
        _insert_user(connection)
        _insert_workflow(connection, "wf-trash", "Trash me", active=True, owner="owner-test")
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', 'wf-trash', 'owner-test', 'view')"
        ))
        connection.execute(text(
            "INSERT INTO edit_locks (object_type, object_id, user_id, token_hash, expires_at) "
            "VALUES ('workflow', 'wf-trash', 'owner-test', 'hash', :expires_at)"
        ), {"expires_at": now + timedelta(minutes=5)})

        assert trash_workflow(connection, "wf-trash", now) is True
        state = connection.execute(text(
            "SELECT deleted_at, active FROM workflows WHERE id = 'wf-trash'"
        )).one()
        assert state.deleted_at == now
        assert state.active is False
        assert connection.execute(text(
            "SELECT count(*) FROM edit_locks WHERE object_type = 'workflow' AND object_id = 'wf-trash'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE object_type = 'workflow' AND object_id = 'wf-trash'"
        )).scalar_one() == 1
        assert trash_workflow(connection, "wf-trash", now) is False
        assert trash_workflow(connection, "missing", now) is False


def test_list_trash_includes_workflows_and_macros_with_owners_and_order(db_engine):
    cutoff = now - timedelta(days=trash_retention_days)
    with db_engine.begin() as connection:
        _insert_user(connection)
        _insert_workflow(connection, "wf-admin", "Admin workflow", deleted_at=now - timedelta(days=1))
        _insert_workflow(connection, "wf-owner", "Owned workflow", owner="owner-test", deleted_at=now - timedelta(days=2))
        _insert_workflow(connection, "wf-expired", "Expired", deleted_at=cutoff)
        _insert_workflow(connection, "wf-sort-z", "Zulu workflow", deleted_at=now - timedelta(days=5))
        _insert_workflow(connection, "wf-sort-a", "Alpha workflow", deleted_at=now - timedelta(days=5))
        _insert_macro(connection, "macro-admin", "Admin module", archived_at=now - timedelta(days=3))
        _insert_macro(connection, "macro-owner", "Owned module", archived_at=now - timedelta(days=4), owner="owner-test")

        entries = list_trash(connection, now)

    assert [(entry["type"], entry["id"]) for entry in entries] == [
        ("workflow", "wf-admin"),
        ("workflow", "wf-owner"),
        ("macro", "macro-admin"),
        ("macro", "macro-owner"),
        ("workflow", "wf-sort-a"),
        ("workflow", "wf-sort-z"),
    ]
    assert entries[0] == {
        "type": "workflow", "id": "wf-admin", "name": "Admin workflow", "owner": "Admin",
        "deleted_at": (now - timedelta(days=1)).isoformat(),
        "purge_at": (now - timedelta(days=1) + timedelta(days=30)).isoformat(),
    }
    assert entries[1]["owner"] == "Test Owner"
    assert entries[2]["name"] == "Admin module"
    assert entries[3]["owner"] == "Test Owner"
    assert entries[3]["deleted_at"] == (now - timedelta(days=4)).isoformat()


def test_restore_workflow_renames_conflicts_and_rejects_expired(db_engine):
    cutoff = now - timedelta(days=trash_retention_days)
    with db_engine.begin() as connection:
        _insert_workflow(connection, "wf-free", "Free", deleted_at=now - timedelta(days=1))
        _insert_workflow(connection, "wf-conflict-1", "Shared", deleted_at=now - timedelta(days=1))
        _insert_workflow(connection, "wf-conflict-2", "Shared", deleted_at=now - timedelta(days=2))
        _insert_workflow(connection, "wf-existing", "Shared")
        _insert_workflow(connection, "wf-expired", "Expired", deleted_at=cutoff)

        assert restore_workflow(connection, "wf-free", admin, now) == {"id": "wf-free", "name": "Free"}
        assert restore_workflow(connection, "wf-conflict-1", admin, now) == {
            "id": "wf-conflict-1", "name": "Shared (wiederhergestellt)"
        }
        assert restore_workflow(connection, "wf-conflict-2", admin, now) == {
            "id": "wf-conflict-2", "name": "Shared (wiederhergestellt 2)"
        }
        assert restore_workflow(connection, "wf-expired", admin, now) is None
        assert restore_workflow(connection, "missing", admin, now) is None
        state = connection.execute(text(
            "SELECT active, deleted_at FROM workflows WHERE id = 'wf-conflict-2'"
        )).one()
        assert state.active is False
        assert state.deleted_at is None


def test_restore_workflow_truncates_conflict_name_to_200_chars(db_engine):
    base_name = "x" * 200
    with db_engine.begin() as connection:
        _insert_workflow(connection, "wf-long", base_name, deleted_at=now - timedelta(days=1))
        _insert_workflow(connection, "wf-long-live", base_name)
        restored = restore_workflow(connection, "wf-long", admin, now)

    assert restored is not None
    assert restored["name"].endswith(" (wiederhergestellt)")
    assert len(restored["name"]) == 200


def test_restore_macro_only_within_retention_period(db_engine):
    cutoff = now - timedelta(days=trash_retention_days)
    with db_engine.begin() as connection:
        _insert_macro(connection, "macro-restore", "Restore Module", archived_at=now - timedelta(days=1))
        _insert_macro(connection, "macro-expired", "Expired Module", archived_at=cutoff)

        assert restore_macro(connection, "macro-restore", admin, now) == {
            "id": "macro-restore", "name": "Restore Module"
        }
        assert restore_macro(connection, "macro-expired", admin, now) is None
        assert restore_macro(connection, "missing", admin, now) is None
        assert connection.execute(text(
            "SELECT archived_at FROM macros WHERE id = 'macro-restore'"
        )).scalar_one() is None


def test_purge_trash_deletes_only_expired_workflows_and_access(db_engine):
    cutoff = now - timedelta(days=trash_retention_days)
    with db_engine.begin() as connection:
        _insert_user(connection)
        _insert_workflow(connection, "wf-expired", "Expired", deleted_at=cutoff)
        _insert_workflow(connection, "wf-fresh", "Fresh", deleted_at=cutoff + timedelta(microseconds=1))
        _insert_workflow(connection, "wf-live", "Live")
        _insert_macro(connection, "macro-expired", "Archived Module", archived_at=cutoff)
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', 'wf-expired', 'owner-test', 'view'), ('workflow', 'wf-fresh', 'owner-test', 'view')"
        ))
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) VALUES ('asset-expired', 'wf-expired', 'Asset', 'done')"
        ))

        assert purge_trash(connection, now) == 1
        assert connection.execute(text("SELECT count(*) FROM workflows WHERE id = 'wf-expired'")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM assets WHERE id = 'asset-expired'")).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE object_type = 'workflow' AND object_id = 'wf-expired'"
        )).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM workflows WHERE id IN ('wf-fresh', 'wf-live')")).scalar_one() == 2
        assert connection.execute(text(
            "SELECT archived_at FROM macros WHERE id = 'macro-expired'"
        )).scalar_one() == cutoff
