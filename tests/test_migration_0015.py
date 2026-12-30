"""Tests for the session device-label migration."""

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


def test_session_devices_migration_upgrade_downgrade_round_trip(db_engine: Engine) -> None:
    """Add the device label with an empty default and remove it on downgrade."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        command.downgrade(config, "0014")
        connection.execute(
            text("INSERT INTO users (id, email, role) VALUES ('user-0015', 'user-0015@example.test', 'user')")
        )
        connection.execute(
            text(
                "INSERT INTO sessions (id, user_id, token_hash, expires_at, last_seen_at, user_agent) "
                "VALUES ('session-0015', 'user-0015', :token_hash, now() + interval '1 day', now(), 'legacy-agent')"
            ),
            {"token_hash": "a" * 64},
        )

        command.upgrade(config, "0015")
        device_label = connection.execute(
            text("SELECT device_label FROM sessions WHERE id = 'session-0015'")
        ).scalar_one()
        columns_after_upgrade = {column["name"]: column for column in inspect(connection).get_columns("sessions")}

        command.downgrade(config, "0014")
        columns_after_downgrade = {column["name"] for column in inspect(connection).get_columns("sessions")}

    assert device_label == ""
    assert columns_after_upgrade["device_label"]["nullable"] is False
    assert columns_after_upgrade["device_label"]["default"] is not None
    assert "device_label" not in columns_after_downgrade
