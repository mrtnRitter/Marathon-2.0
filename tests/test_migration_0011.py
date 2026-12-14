"""Tests for the profile schema migration."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection):
    """Bind Alembic commands to the current test connection."""
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def test_profiles_migration_upgrade_downgrade_round_trip(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0010")
        command.upgrade(_alembic_config(connection), "0011")

        inspector = inspect(connection)
        assert {"profiles", "profile_revisions"} <= set(inspector.get_table_names())
        assert {column["name"] for column in inspector.get_columns("profiles")} == {
            "id", "module_type_id", "kind", "name", "owner_user_id", "values", "revision",
            "deleted_at", "created_at", "updated_at",
        }
        assert {column["name"] for column in inspector.get_columns("profile_revisions")} == {
            "profile_id", "revision", "name", "values", "created_at",
        }
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0011"

        command.downgrade(_alembic_config(connection), "0010")
        inspector = inspect(connection)
        assert "profiles" not in inspector.get_table_names()
        assert "profile_revisions" not in inspector.get_table_names()
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0010"
