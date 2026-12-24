"""Tests for reshare access-level migration."""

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


def test_share_levels_migration_upgrade_downgrade_round_trip(db_engine: Engine) -> None:
    """Map enabled legacy flags to reshare and keep disabled grants at use."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        command.downgrade(config, "0012")
        connection.execute(text(
            "INSERT INTO users (id, email, role) VALUES "
            "('recipient-0013', 'recipient-0013@example.test', 'user')"
        ))
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, has_input) "
            "VALUES ('module-0013', 'Module', 'test', 'box', false)"
        ))
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, settings, can_reshare) VALUES "
            "('preset-reshare-0013', 'Enabled preset', 'module-0013', '{}', true), "
            "('preset-use-0013', 'Use preset', 'module-0013', '{}', false)"
        ))
        connection.execute(text(
            'INSERT INTO profiles (id, module_type_id, kind, name, "values", can_reshare) VALUES '
            "('profile-reshare-0013', 'module-0013', 'digital_silence', 'Enabled profile', '{}', true), "
            "('profile-use-0013', 'module-0013', 'digital_silence', 'Use profile', '{}', false)"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) VALUES "
            "('preset', 'preset-reshare-0013', 'recipient-0013', 'use'), "
            "('preset', 'preset-use-0013', 'recipient-0013', 'use'), "
            "('profile', 'profile-reshare-0013', 'recipient-0013', 'use'), "
            "('profile', 'profile-use-0013', 'recipient-0013', 'use')"
        ))

        command.upgrade(config, "0013")
        assert connection.execute(text(
            "SELECT object_type, object_id, access FROM object_shares "
            "WHERE object_id LIKE '%-0013' ORDER BY object_type, object_id"
        )).all() == [
            ("preset", "preset-reshare-0013", "reshare"),
            ("preset", "preset-use-0013", "use"),
            ("profile", "profile-reshare-0013", "reshare"),
            ("profile", "profile-use-0013", "use"),
        ]
        assert "can_reshare" not in {column["name"] for column in inspect(connection).get_columns("presets")}
        assert "can_reshare" not in {column["name"] for column in inspect(connection).get_columns("profiles")}
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0013"

        command.downgrade(config, "0012")
        assert connection.execute(text(
            "SELECT object_id, access FROM object_shares WHERE object_id LIKE '%-0013' ORDER BY object_id"
        )).all() == [
            ("preset-reshare-0013", "use"),
            ("preset-use-0013", "use"),
            ("profile-reshare-0013", "use"),
            ("profile-use-0013", "use"),
        ]
        assert connection.execute(text(
            "SELECT id, can_reshare FROM presets WHERE id LIKE 'preset-%-0013' ORDER BY id"
        )).all() == [("preset-reshare-0013", True), ("preset-use-0013", False)]
        assert connection.execute(text(
            "SELECT id, can_reshare FROM profiles WHERE id LIKE 'profile-%-0013' ORDER BY id"
        )).all() == [("profile-reshare-0013", True), ("profile-use-0013", False)]
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0012"
