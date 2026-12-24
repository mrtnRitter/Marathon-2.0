"""Tests for user preset and profile schema changes."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection: Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _existing_rows(connection: Connection) -> dict:
    return {
        table: connection.execute(text(f"SELECT to_jsonb(item) FROM {table} AS item WHERE {where}")).scalar_one()
        for table, where in (
            ("presets", "id = 'preset-0012'"),
            ("profiles", "id = 'profile-0012'"),
            ("object_shares", "object_id = 'preset-0012'"),
        )
    }


def test_user_presets_migration_upgrade_downgrade_round_trip(db_engine: Engine) -> None:
    """Preserve existing rows and add only the new columns with their defaults."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        command.downgrade(config, "0011")
        connection.execute(text(
            "INSERT INTO users (id, email, role) VALUES ('recipient-0012', 'recipient-0012@example.test', 'user')"
        ))
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, has_input) "
            "VALUES ('module-0012', 'Module', 'test', 'box', false)"
        ))
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, settings, locked_keys, hidden_keys) "
            "VALUES ('preset-0012', 'Existing preset', 'module-0012', '{\"key\": 1}', '[\"key\"]', '[\"key\"]')"
        ))
        connection.execute(text(
            'INSERT INTO profiles (id, module_type_id, kind, name, "values") '
            "VALUES ('profile-0012', 'module-0012', 'audio', 'Existing profile', '{\"key\": 2}')"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', 'preset-0012', 'recipient-0012', 'use')"
        ))
        existing = _existing_rows(connection)
        columns_before = {table: {col["name"] for col in inspect(connection).get_columns(table)} for table in existing}

        command.upgrade(config, "0012")
        assert _existing_rows(connection) == {
            "presets": {**existing["presets"], "base_locked_keys": [], "base_hidden_keys": [],
                        "can_reshare": False, "share_blocked": False},
            "profiles": {**existing["profiles"], "can_reshare": False},
            "object_shares": {**existing["object_shares"], "granted_by": None},
        }
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0012"

        command.downgrade(config, "0011")
        for table, columns in columns_before.items():
            assert {col["name"] for col in inspect(connection).get_columns(table)} == columns
        assert _existing_rows(connection) == existing
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0011"


def test_user_presets_migration_cascades_share_when_grantor_is_deleted(db_engine: Engine) -> None:
    """Deleting the grantor removes the onward share but not the recipient or a direct share."""
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0013")
        connection.execute(text(
            "INSERT INTO users (id, email, role) VALUES "
            "('grantor-0012', 'grantor-0012@example.test', 'user'), "
            "('recipient-0012', 'recipient-0012@example.test', 'user')"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access, granted_by) VALUES "
            "('preset', 'direct-0012', 'recipient-0012', 'use', NULL), "
            "('preset', 'onward-0012', 'recipient-0012', 'use', 'grantor-0012')"
        ))
        connection.execute(text("DELETE FROM users WHERE id = 'grantor-0012'"))
        assert connection.execute(text(
            "SELECT object_id FROM object_shares WHERE user_id = 'recipient-0012'"
        )).scalars().all() == ["direct-0012"]
