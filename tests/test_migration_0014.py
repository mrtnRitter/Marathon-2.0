"""Tests for the owner-only sharing migration of presets and profiles."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection: Connection) -> Config:
    """Bind Alembic migration commands to the test transaction."""
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _shares(connection: Connection) -> list[tuple]:
    return connection.execute(text(
        "SELECT object_type, object_id, user_id, access FROM object_shares "
        "WHERE object_id LIKE '%-0014' ORDER BY object_type, object_id, user_id NULLS FIRST"
    )).all()


def test_owner_sharing_migration_upgrade_downgrade_round_trip(db_engine: Engine) -> None:
    """Drop onward grants, turn reshare into use and share standard presets with everyone."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        command.downgrade(config, "0013")
        connection.execute(text(
            "INSERT INTO users (id, email, role) VALUES "
            "('owner-0014', 'owner-0014@example.test', 'user'), ('first-0014', 'first-0014@example.test', 'user'), "
            "('second-0014', 'second-0014@example.test', 'user')"
        ))
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, has_input) "
            "VALUES ('module-0014', 'Module', 'test', 'box', false)"
        ))
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, settings, owner_user_id, is_standard) VALUES "
            "('preset-0014', 'Owned preset', 'module-0014', '{}', 'owner-0014', false), "
            "('standard-0014', 'Standard', 'module-0014', '{}', NULL, true)"
        ))
        connection.execute(text(
            'INSERT INTO profiles (id, module_type_id, kind, name, "values", owner_user_id) VALUES '
            "('profile-0014', 'module-0014', 'digital_silence', 'Owned profile', '{}', 'owner-0014')"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access, granted_by) VALUES "
            "('preset', 'preset-0014', 'first-0014', 'reshare', NULL), "
            "('preset', 'preset-0014', 'second-0014', 'use', 'first-0014'), "
            "('profile', 'profile-0014', 'first-0014', 'use', NULL), "
            "('profile', 'profile-0014', 'second-0014', 'reshare', 'first-0014'), "
            "('preset', 'standard-0014', 'first-0014', 'reshare', NULL)"
        ))

        command.upgrade(config, "0014")
        assert _shares(connection) == [
            ("preset", "preset-0014", "first-0014", "use"),
            ("preset", "standard-0014", None, "use"),
            ("profile", "profile-0014", "first-0014", "use"),
        ]
        assert "granted_by" not in {column["name"] for column in inspect(connection).get_columns("object_shares")}
        rejected = connection.begin_nested()
        try:
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('profile', 'profile-0014', 'second-0014', 'reshare')"
            ))
        except Exception:
            rejected.rollback()
        else:
            raise AssertionError("reshare level must be rejected")

        command.downgrade(config, "0013")
        assert "granted_by" in {column["name"] for column in inspect(connection).get_columns("object_shares")}
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0014"
