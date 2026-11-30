"""Integration tests for workflow trash and restoring the watchfolder macro."""

# IMPORTS
from alembic import command
from sqlalchemy import DateTime, inspect, text

from marathon.server.db.engine import migrations_dir


# FUNC
def _migration_config(connection):
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def test_upgrade_adds_nullable_timezone_aware_deleted_at(db_engine):
    with db_engine.begin() as connection:
        command.upgrade(_migration_config(connection), "head")

    deleted_at = next(
        column for column in inspect(db_engine).get_columns("workflows")
        if column["name"] == "deleted_at"
    )
    assert deleted_at["nullable"] is True
    assert isinstance(deleted_at["type"], DateTime)
    assert deleted_at["type"].timezone is True


def test_upgrade_unarchives_only_watchfolder(db_engine):
    with db_engine.begin() as connection:
        config = _migration_config(connection)
        command.downgrade(config, "0013")
        connection.execute(text("""
            INSERT INTO macros (id, current_version, archived_at)
            VALUES ('watchfolder', 1, now()), ('other-archived', 1, now())
            ON CONFLICT (id) DO UPDATE SET archived_at = EXCLUDED.archived_at
        """))

        connection.execute(text(
            "UPDATE macros SET updated_at = now() - interval '1 day' WHERE id = 'watchfolder'"
        ))
        previous_updated_at = connection.execute(text(
            "SELECT updated_at FROM macros WHERE id = 'watchfolder'"
        )).scalar_one()
        command.upgrade(config, "head")
        archived_at = dict(connection.execute(text(
            "SELECT id, archived_at FROM macros WHERE id IN ('watchfolder', 'other-archived')"
        )).all())
        current_updated_at = connection.execute(text(
            "SELECT updated_at FROM macros WHERE id = 'watchfolder'"
        )).scalar_one()

    assert archived_at["watchfolder"] is None
    assert archived_at["other-archived"] is not None
    assert current_updated_at == previous_updated_at


def test_downgrade_removes_deleted_workflows_and_access_rows(db_engine):
    with db_engine.begin() as connection:
        config = _migration_config(connection)
        command.upgrade(config, "head")
        connection.execute(text("""
            INSERT INTO workflows (id, name, deleted_at)
            VALUES ('wf-deleted', 'Deleted', now())
        """))
        connection.execute(text(
            "INSERT INTO workflows (id, name) VALUES ('wf-kept', 'Kept')"
        ))
        connection.execute(text("""
            INSERT INTO users (id, email, role)
            VALUES ('user-trash-lock', 'trash-lock@example.test', 'user')
        """))
        connection.execute(text("""
            INSERT INTO object_shares (object_type, object_id, user_id, access)
            VALUES ('workflow', 'wf-deleted', NULL, 'view')
        """))
        connection.execute(text("""
            INSERT INTO edit_locks (object_type, object_id, user_id, token_hash, expires_at)
            VALUES ('workflow', 'wf-deleted', 'user-trash-lock', 'hash', now() + interval '1 hour')
        """))

        command.downgrade(config, "0013")
        assert connection.execute(text(
            "SELECT count(*) FROM workflows WHERE id = 'wf-deleted'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM workflows WHERE id = 'wf-kept'"
        )).scalar_one() == 1
        assert connection.execute(text(
            "SELECT count(*) FROM object_shares "
            "WHERE object_type = 'workflow' AND object_id = 'wf-deleted'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM edit_locks "
            "WHERE object_type = 'workflow' AND object_id = 'wf-deleted'"
        )).scalar_one() == 0
        assert "deleted_at" not in {
            column["name"] for column in inspect(connection).get_columns("workflows")
        }

        command.upgrade(config, "head")
        assert "deleted_at" in {
            column["name"] for column in inspect(connection).get_columns("workflows")
        }
