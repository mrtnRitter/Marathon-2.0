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
    assert "presets" in inspector.get_table_names()
    columns = {column["name"]: column for column in inspector.get_columns("presets")}
    assert set(columns) == {"id", "name", "description", "owner_user_id", "created_at", "updated_at"}
    assert columns["id"]["nullable"] is False
    assert columns["name"]["nullable"] is False
    assert columns["description"]["nullable"] is False
    assert columns["description"]["default"] is not None
    assert columns["owner_user_id"]["nullable"] is True
    assert columns["created_at"]["default"] is not None
    assert columns["updated_at"]["default"] is not None
    assert inspector.get_pk_constraint("presets")["name"] == "presets_pkey"
    owner_fk = next(item for item in inspector.get_foreign_keys("presets") if item["name"] == "fk_presets_owner_user_id_users")
    assert owner_fk["referred_table"] == "users"
    assert owner_fk["options"]["ondelete"] == "SET NULL"

    with db_engine.begin() as connection:
        user = create_test_user(connection, "preset-schema@example.test")
        connection.execute(text("INSERT INTO presets (id, name) VALUES ('preset-schema', 'Schema')"))
        defaults = connection.execute(text(
            "SELECT description, created_at, updated_at FROM presets WHERE id = 'preset-schema'"
        )).mappings().one()
        assert defaults["description"] == ""
        assert defaults["created_at"] is not None
        assert defaults["updated_at"] is not None
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', 'preset-schema', :user_id, 'view')"
        ), {"user_id": user.id})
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
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', 'preset-migration', :user_id, 'view')"
        ), {"user_id": user.id})
        connection.execute(text(
            "INSERT INTO edit_locks (object_type, object_id, user_id, token_hash, expires_at) "
            "VALUES ('preset', 'preset-migration', :user_id, 'migration-lock', now() + interval '1 hour')"
        ), {"user_id": user.id})
        connection.execute(text(
            "INSERT INTO object_events (object_type, object_id, actor_user_id, actor_name, text) "
            "VALUES ('preset', 'preset-migration', :user_id, 'Migration', 'Created')"
        ), {"user_id": user.id})
        command.downgrade(_alembic_config(connection), "0001")

    inspector = inspect(db_engine)
    assert "presets" not in inspector.get_table_names()
    expected_object_type_check = "object_type = ANY (ARRAY['workflow'::text, 'macro'::text])"
    for table, constraint_name in (
        ("object_shares", "ck_object_shares_object_type"),
        ("edit_locks", "ck_edit_locks_object_type"),
    ):
        constraints = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints(table)}
        assert constraints[constraint_name] == expected_object_type_check
    with db_engine.connect() as connection:
        for table in ("object_shares", "edit_locks", "object_events"):
            assert connection.execute(text(
                f"SELECT count(*) FROM {table} WHERE object_type = 'preset'"
            )).scalar_one() == 0

    assert upgrade_database(db_engine) == "0002"
    assert "presets" in inspect(db_engine).get_table_names()


def test_preset_require_access_texts(db_engine):
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "preset-owner-access@example.test")
        reader = create_test_user(connection, "preset-reader-access@example.test")
        admin = create_test_user(connection, "preset-admin-access@example.test", "admin")
        connection.execute(text(
            "INSERT INTO presets (id, name, owner_user_id) VALUES ('preset-private', 'Private', :owner_id)"
        ), {"owner_id": owner.id})
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', 'preset-private', :reader_id, 'view')"
        ), {"reader_id": reader.id})

    with db_engine.connect() as connection:
        invisible = AuthUser(reader.id, reader.email, reader.display_name, reader.role, reader.session_id)
        with pytest.raises(HTTPException) as missing:
            require_access(connection, invisible, "preset", "preset-missing", "view")
        assert missing.value.status_code == 404
        assert missing.value.detail == "Preset nicht gefunden"
        with pytest.raises(HTTPException) as forbidden:
            require_access(connection, invisible, "preset", "preset-private", "owner")
        assert forbidden.value.status_code == 403
        assert forbidden.value.detail == "Keine Berechtigung für dieses Preset"
        assert require_access(connection, owner, "preset", "preset-private", "owner") == "owner"
        assert require_access(connection, admin, "preset", "preset-private", "owner") == "owner"

        with pytest.raises(HTTPException) as workflow_error:
            require_access(connection, invisible, "workflow", "workflow-missing", "view")
        assert workflow_error.value.detail == "Workflow nicht gefunden"
        with pytest.raises(HTTPException) as module_error:
            require_access(connection, invisible, "macro", "macro-missing", "view")
        assert module_error.value.detail == "Modul nicht gefunden"
