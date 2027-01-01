"""Tests for recording asset-retention completion times."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection: Connection) -> Config:
    """Bind Alembic migration commands to the test transaction."""
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _returned_completion(connection: Connection, statement: str, values: dict[str, str]):
    """Return a completion timestamp and the timestamp of its SQL statement."""
    return connection.execute(text(statement), values).one()


# MAIN
def test_asset_completion_timestamp_tracks_terminal_transitions(db_engine: Engine) -> None:
    """Set completion only on entering a terminal state and preserve legacy NULLs."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        command.downgrade(config, "0016")
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('completion-wf', 'Completion')"))
        connection.execute(
            text("INSERT INTO assets (id, workflow_id, name, status) VALUES ('legacy-terminal', 'completion-wf', 'Legacy', 'done')")
        )
        command.upgrade(config, "head")

        legacy = _returned_completion(
            connection,
            "UPDATE assets SET status = 'failed' WHERE id = 'legacy-terminal' "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )
        assert legacy.retention_finished_at is None

        active = _returned_completion(
            connection,
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('active-asset', 'completion-wf', 'Active', 'pending') "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )
        assert active.retention_finished_at is None

        terminal_insertions = []
        for status in ("done", "failed", "cancelled"):
            terminal_insertions.append(
                _returned_completion(
                    connection,
                    "INSERT INTO assets (id, workflow_id, name, status) "
                    "VALUES (:id, 'completion-wf', :name, :status) "
                    "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
                    {"id": f"new-{status}", "name": f"New {status}", "status": status},
                )
            )

        initial = _returned_completion(
            connection,
            "UPDATE assets SET status = 'done' WHERE id = 'active-asset' "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )
        terminal_to_terminal = _returned_completion(
            connection,
            "UPDATE assets SET status = 'failed' WHERE id = 'active-asset' "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )
        metadata_only = _returned_completion(
            connection,
            "UPDATE assets SET name = 'Renamed' WHERE id = 'active-asset' "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )
        returned_to_active = _returned_completion(
            connection,
            "UPDATE assets SET status = 'in_progress' WHERE id = 'active-asset' "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )
        connection.execute(text("SELECT pg_sleep(0.01)"))
        completed_again = _returned_completion(
            connection,
            "UPDATE assets SET status = 'cancelled' WHERE id = 'active-asset' "
            "RETURNING retention_finished_at, statement_timestamp() AS statement_time",
            {},
        )

    assert all(row.retention_finished_at is not None for row in terminal_insertions)
    assert all(row.retention_finished_at == row.statement_time for row in terminal_insertions)
    assert all(row.retention_finished_at.tzinfo is not None for row in terminal_insertions)
    assert initial.retention_finished_at == initial.statement_time
    assert terminal_to_terminal.retention_finished_at == initial.retention_finished_at
    assert metadata_only.retention_finished_at == initial.retention_finished_at
    assert returned_to_active.retention_finished_at is None
    assert completed_again.retention_finished_at == completed_again.statement_time
    assert completed_again.retention_finished_at > initial.retention_finished_at


def test_asset_completion_migration_downgrade_removes_only_trigger_objects(db_engine: Engine) -> None:
    """Remove the completion trigger and function without deleting assets."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('downgrade-wf', 'Downgrade')"))
        connection.execute(
            text("INSERT INTO assets (id, workflow_id, name, status) VALUES ('retained-asset', 'downgrade-wf', 'Retained', 'done')")
        )
        command.downgrade(config, "0016")

        trigger_exists = connection.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'marathon_assets_retention_finished_at' AND NOT tgisinternal)")
        ).scalar_one()
        function_exists = connection.execute(
            text("SELECT to_regprocedure('marathon_set_asset_retention_finished_at()') IS NOT NULL")
        ).scalar_one()
        asset = connection.execute(
            text("SELECT id, status, retention_finished_at FROM assets WHERE id = 'retained-asset'")
        ).one()

    assert trigger_exists is False
    assert function_exists is False
    assert asset.id == "retained-asset"
    assert asset.status == "done"
    assert asset.retention_finished_at is not None
