"""Tests for watchfolder scan pagination migration."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
import pytest

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _table_shape(connection, table):
    inspector = inspect(connection)
    columns = tuple(sorted(
        (
            column["name"], str(column["type"]), column["nullable"], column["default"],
            column.get("identity"),
        )
        for column in inspector.get_columns(table)
    ))
    indexes = tuple(sorted(
        (index["name"], tuple(index["column_names"]), index["unique"])
        for index in inspector.get_indexes(table)
    ))
    checks = tuple(sorted(
        (check["name"], check["sqltext"])
        for check in inspector.get_check_constraints(table)
    ))
    unique_constraints = tuple(sorted(
        (constraint["name"], tuple(constraint["column_names"]))
        for constraint in inspector.get_unique_constraints(table)
    ))
    return columns, indexes, checks, unique_constraints


def test_upgrade_downgrade_watch_scan_pages(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0007")
        before = {
            table: _table_shape(connection, table)
            for table in ("worker_scan_requests", "watch_files", "watch_modules")
        }
        connection.execute(text(
            "INSERT INTO workers (id, name, status) VALUES ('migration-0008-worker', 'Worker', 'ready')"
        ))
        connection.execute(text(
            "INSERT INTO workflows (id, name) VALUES ('migration-0008-workflow', 'Workflow')"
        ))
        connection.execute(text(
            "INSERT INTO worker_scan_requests "
            "(id, worker_id, workflow_id, module_id, module_name, next_scan_at, settings, expires_at, result) "
            "VALUES ('old-scan-request', 'migration-0008-worker', 'migration-0008-workflow', "
            "'watch-module', 'Watch module', now(), '{}'::jsonb, now(), '{\"old\": true}'::jsonb)"
        ))

        command.upgrade(_alembic_config(connection), "0008")

        inspector = inspect(connection)
        request_columns = {column["name"]: column for column in inspector.get_columns("worker_scan_requests")}
        assert "result" not in request_columns
        assert request_columns["scan_no"]["type"].__class__.__name__ == "BIGINT"
        assert request_columns["scan_no"].get("identity") is not None
        assert request_columns["scan_state"]["nullable"] is False
        assert request_columns["scan_state"]["default"] == "'pending'::text"
        assert request_columns["next_seq"]["nullable"] is False
        assert request_columns["next_seq"]["default"] == "0"
        assert request_columns["last_heartbeat_at"]["nullable"] is True
        checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints("worker_scan_requests")}
        assert "ck_worker_scan_requests_scan_state" in checks
        assert all(state in checks["ck_worker_scan_requests_scan_state"] for state in (
            "pending", "running", "completed", "aborted",
        ))
        assert connection.execute(text("SELECT count(*) FROM worker_scan_requests")).scalar_one() == 0

        file_columns = {column["name"]: column for column in inspector.get_columns("watch_files")}
        assert file_columns["last_scan_no"]["nullable"] is True
        file_indexes = {
            (tuple(index["column_names"]), index["unique"])
            for index in inspector.get_indexes("watch_files")
        }
        assert (("workflow_id", "module_id", "last_scan_no"), False) in file_indexes
        module_columns = {column["name"]: column for column in inspector.get_columns("watch_modules")}
        assert module_columns["run_new_count"]["nullable"] is False
        assert module_columns["run_new_count"]["default"] == "0"

        connection.execute(text(
            "INSERT INTO worker_scan_requests "
            "(id, worker_id, workflow_id, module_id, module_name, next_scan_at, settings, expires_at) "
            "VALUES ('new-scan-one', 'migration-0008-worker', 'migration-0008-workflow', "
            "'watch-module', 'Watch module', now(), '{}'::jsonb, now()), "
            "('new-scan-two', 'migration-0008-worker', 'migration-0008-workflow', "
            "'watch-module', 'Watch module', now(), '{}'::jsonb, now())"
        ))
        scans = connection.execute(text(
            "SELECT scan_no, scan_state, next_seq, last_heartbeat_at "
            "FROM worker_scan_requests ORDER BY scan_no"
        )).mappings().all()
        assert len(scans) == 2
        assert scans[0]["scan_no"] < scans[1]["scan_no"]
        assert [scan["scan_state"] for scan in scans] == ["pending", "pending"]
        assert [scan["next_seq"] for scan in scans] == [0, 0]
        assert all(scan["last_heartbeat_at"] is None for scan in scans)
        with pytest.raises(IntegrityError):
            with connection.begin_nested():
                connection.execute(text(
                    "UPDATE worker_scan_requests SET scan_state = 'invalid' WHERE id = 'new-scan-one'"
                ))

        command.downgrade(_alembic_config(connection), "0007")
        inspector = inspect(connection)
        downgraded_columns = {
            column["name"]: column for column in inspector.get_columns("worker_scan_requests")
        }
        assert downgraded_columns["result"]["nullable"] is True
        assert "scan_no" not in downgraded_columns
        assert "last_scan_no" not in {column["name"] for column in inspector.get_columns("watch_files")}
        assert "run_new_count" not in {column["name"] for column in inspector.get_columns("watch_modules")}
        assert connection.execute(text("SELECT count(*) FROM worker_scan_requests")).scalar_one() == 0
        after = {
            table: _table_shape(connection, table)
            for table in ("worker_scan_requests", "watch_files", "watch_modules")
        }
        assert after == before
