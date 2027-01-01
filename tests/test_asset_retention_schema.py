"""Tests for workflow asset-retention schema migrations."""

# IMPORTS
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection: Connection) -> Config:
    """Bind Alembic migration commands to the test transaction."""
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def test_asset_retention_migration_defaults_without_backfill_and_downgrades(db_engine: Engine) -> None:
    """Use safe defaults, leave old asset completion times NULL, and undo all schema additions."""
    with db_engine.begin() as connection:
        config = _alembic_config(connection)
        command.downgrade(config, "0015")
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('legacy-wf', 'Legacy')"))
        connection.execute(
            text("INSERT INTO assets (id, workflow_id, name, status) VALUES ('legacy-asset', 'legacy-wf', 'old.mov', 'done')")
        )
        connection.execute(
            text("INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) VALUES ('legacy-wf', 'watch', now())")
        )
        connection.execute(
            text(
                "INSERT INTO watch_files (workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id) "
                "VALUES ('legacy-wf', 'watch', '/old.mov', 10, 1, now(), 'legacy-asset')"
            )
        )

        command.upgrade(config, "head")
        retention_values = connection.execute(
            text(
                "SELECT w.asset_retention_mode, w.asset_retention_days, a.retention_finished_at, wf.retention_purged, "
                "a.name, a.status, wf.path, wf.size, wf.mtime_ns, wf.asset_id "
                "FROM workflows w JOIN assets a ON a.workflow_id = w.id "
                "JOIN watch_files wf ON wf.asset_id = a.id WHERE a.id = 'legacy-asset'"
            )
        ).one()
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('new-wf', 'New')"))
        new_workflow = connection.execute(
            text("SELECT asset_retention_mode, asset_retention_days FROM workflows WHERE id = 'new-wf'")
        ).one()
        indexes = {index["name"]: index for index in inspect(connection).get_indexes("assets")}
        retention_index = indexes.get("ix_assets_retention_candidates")
        checks_after_upgrade = {check["name"] for check in inspect(connection).get_check_constraints("workflows")}

        command.downgrade(config, "0015")
        workflow_columns = {column["name"] for column in inspect(connection).get_columns("workflows")}
        asset_columns = {column["name"] for column in inspect(connection).get_columns("assets")}
        watch_file_columns = {column["name"] for column in inspect(connection).get_columns("watch_files")}
        remaining_indexes = {index["name"] for index in inspect(connection).get_indexes("assets")}
        remaining_checks = {check["name"] for check in inspect(connection).get_check_constraints("workflows")}

    assert tuple(retention_values) == ("default", None, None, False, "old.mov", "done", "/old.mov", 10, 1, "legacy-asset")
    assert tuple(new_workflow) == ("default", None)
    assert retention_index is not None
    assert retention_index["column_names"] == ["workflow_id", "retention_finished_at", "id"]
    assert "retention_finished_at IS NOT NULL" in str(retention_index.get("dialect_options", {}))
    assert "ck_workflows_asset_retention" in checks_after_upgrade
    assert "asset_retention_mode" not in workflow_columns
    assert "asset_retention_days" not in workflow_columns
    assert "retention_finished_at" not in asset_columns
    assert "retention_purged" not in watch_file_columns
    assert "ix_assets_retention_candidates" not in remaining_indexes
    assert "ck_workflows_asset_retention" not in remaining_checks


def test_workflow_asset_retention_modes_enforce_mode_and_days_pairing(db_engine: Engine) -> None:
    """Allow the three valid settings and reject invalid modes or day counts."""
    valid_settings = [("default", None), ("days", 1), ("unlimited", None)]
    invalid_settings = [
        ("invalid", None),
        ("default", 1),
        ("days", None),
        ("days", 0),
        ("unlimited", 1),
    ]

    with db_engine.begin() as connection:
        for index, (mode, days) in enumerate(valid_settings):
            connection.execute(
                text(
                    "INSERT INTO workflows (id, name, asset_retention_mode, asset_retention_days) "
                    "VALUES (:id, :name, :mode, :days)"
                ),
                {"id": f"valid-{index}", "name": f"Valid {index}", "mode": mode, "days": days},
            )
        for index, (mode, days) in enumerate(invalid_settings):
            with pytest.raises(IntegrityError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "INSERT INTO workflows (id, name, asset_retention_mode, asset_retention_days) "
                            "VALUES (:id, :name, :mode, :days)"
                        ),
                        {"id": f"invalid-{index}", "name": f"Invalid {index}", "mode": mode, "days": days},
                    )
