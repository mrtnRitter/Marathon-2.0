"""Integration tests for the preset schema and shared access rules."""

from alembic import command
from alembic.config import Config
import pytest
from fastapi import HTTPException
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from auth_helpers import create_test_user
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.engine import migrations_dir, upgrade_database
from marathon.server.db.object_access import require_access


def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def test_presets_table_and_object_type_constraints(db_engine):
    inspector = inspect(db_engine)
    assert {"presets", "preset_revisions"} <= set(inspector.get_table_names())
    columns = {column["name"]: column for column in inspector.get_columns("presets")}
    assert set(columns) == {
        "id", "name", "description", "owner_user_id", "created_at", "updated_at",
        "module_type_id", "settings", "locked_keys", "revision", "hidden_keys", "is_standard", "deleted_at",
        "base_locked_keys", "base_hidden_keys", "can_reshare", "share_blocked",
    }
    assert columns["id"]["nullable"] is False
    assert columns["name"]["nullable"] is False
    assert columns["description"]["nullable"] is False
    assert columns["description"]["default"] is not None
    assert columns["owner_user_id"]["nullable"] is True
    assert columns["module_type_id"]["nullable"] is True
    assert columns["settings"]["nullable"] is False
    assert columns["settings"]["default"] is not None
    assert columns["locked_keys"]["nullable"] is False
    assert columns["locked_keys"]["default"] is not None
    assert columns["revision"]["nullable"] is False
    assert columns["revision"]["default"] is not None
    assert columns["created_at"]["default"] is not None
    assert columns["updated_at"]["default"] is not None
    assert inspector.get_pk_constraint("presets")["name"] == "presets_pkey"
    owner_fk = next(item for item in inspector.get_foreign_keys("presets") if item["name"] == "fk_presets_owner_user_id_users")
    assert owner_fk["referred_table"] == "users"
    assert owner_fk["options"]["ondelete"] == "SET NULL"

    share_checks = {item["name"]: item["sqltext"] for item in inspect(db_engine).get_check_constraints("object_shares")}
    lock_checks = {item["name"]: item["sqltext"] for item in inspect(db_engine).get_check_constraints("edit_locks")}
    assert "workflow" in share_checks["ck_object_shares_object_type"]
    assert "preset" in share_checks["ck_object_shares_object_type"]
    assert lock_checks["ck_edit_locks_object_type"] == "object_type = 'workflow'::text"

    with db_engine.begin() as connection:
        user = create_test_user(connection, "preset-schema@example.test")
        connection.execute(text("INSERT INTO presets (id, name) VALUES ('preset-schema', 'Schema')"))
        defaults = connection.execute(text(
            "SELECT description, created_at, updated_at FROM presets WHERE id = 'preset-schema'"
        )).mappings().one()
        assert defaults["description"] == ""
        assert defaults["created_at"] is not None
        assert defaults["updated_at"] is not None
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', 'preset-schema', :user_id, 'use')"
        ), {"user_id": user.id})

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO edit_locks (object_type, object_id, user_id, token_hash, expires_at) "
                "VALUES ('preset', 'preset-schema', :user_id, 'preset-lock', now() + interval '1 hour')"
            ), {"user_id": user.id})

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, access) VALUES ('other', 'invalid-share', 'view')"
            ))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO edit_locks (object_type, object_id, user_id, token_hash, expires_at) "
                "VALUES ('other', 'invalid-lock', 'preset-schema-user', 'bad-lock', now() + interval '1 hour')"
            ))


def test_presets_live_trigger(db_engine):
    raw_connection = db_engine.raw_connection()
    driver_connection = raw_connection.driver_connection
    try:
        driver_connection.execute("LISTEN marathon_changes")
        driver_connection.commit()
        with db_engine.begin() as connection:
            connection.execute(text("INSERT INTO presets (id, name) VALUES ('preset-live', 'Live')"))
        notifications = list(driver_connection.notifies(timeout=1, stop_after=1))
        assert [notification.payload for notification in notifications] == ["presets"]
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE presets SET description = 'Changed' WHERE id = 'preset-live'"))
        notifications = list(driver_connection.notifies(timeout=1, stop_after=1))
        assert [notification.payload for notification in notifications] == ["presets"]
    finally:
        raw_connection.close()


def test_presets_owner_set_null_on_user_delete(db_engine):
    with db_engine.begin() as connection:
        user = create_test_user(connection, "preset-owner@example.test")
        connection.execute(text(
            "INSERT INTO presets (id, name, owner_user_id) VALUES ('preset-owner', 'Owned', :user_id)"
        ), {"user_id": user.id})
        connection.execute(text("DELETE FROM users WHERE id = :user_id"), {"user_id": user.id})
        assert connection.execute(text(
            "SELECT owner_user_id FROM presets WHERE id = 'preset-owner'"
        )).scalar_one() is None


def test_presets_downgrade_and_upgrade(db_engine):
    assert "presets" in inspect(db_engine).get_table_names()
    with db_engine.begin() as connection:
        user = create_test_user(connection, "preset-migration@example.test")
        connection.execute(text(
            "INSERT INTO presets (id, name, owner_user_id) VALUES ('preset-migration', 'Migration', :user_id)"
        ), {"user_id": user.id})
        connection.execute(text(
            "INSERT INTO object_events (object_type, object_id, actor_user_id, actor_name, text) "
            "VALUES ('preset', 'preset-migration', :user_id, 'Migration', 'Created')"
        ), {"user_id": user.id})
        command.downgrade(_alembic_config(connection), "0001")

    inspector = inspect(db_engine)
    assert "presets" not in inspector.get_table_names()
    expected_object_type_check = "object_type = 'workflow'::text"
    for table, constraint_name in (
        ("object_shares", "ck_object_shares_object_type"),
        ("edit_locks", "ck_edit_locks_object_type"),
    ):
        constraints = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints(table)}
        assert constraints[constraint_name] == expected_object_type_check
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT count(*) FROM object_events WHERE object_id = 'preset-migration'"
        )).scalar_one() == 1

    assert upgrade_database(db_engine) == "0012"
    assert {"presets", "preset_revisions"} <= set(inspect(db_engine).get_table_names())


