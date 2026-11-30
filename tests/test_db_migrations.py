"""Integration tests for the PostgreSQL schema and CLI."""

# IMPORTS
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import DateTime, inspect, text
from sqlalchemy.exc import IntegrityError

from marathon.server.config import ConfigError, DatabaseConfig, pg_password_file
from marathon.server.db.engine import (
    create_db_engine,
    ensure_database,
    read_password,
    upgrade_database,
)
from marathon.server.db.__main__ import main


# CONFIG
table_names = {
    "module_types", "workflows", "workflow_versions", "workflow_modules",
    "workflow_connections", "workers", "assets", "jobs", "job_assets",
    "asset_history", "log_lines", "watch_modules", "watch_files", "settings", "alembic_version",
    "users", "auth_codes", "auth_failures", "auth_locks", "sessions", "object_shares",
    "edit_locks", "object_events",
    "worker_ephemeral_tokens", "worker_control_sessions", "macros", "macro_versions", "presets",
    "workflow_instances", "workflow_instance_connections",
}


# FUNC
def _write_server_config(path: Path, config: DatabaseConfig) -> None:
    """Write an isolated server config for CLI tests."""
    path.write_text(
        "host = \"127.0.0.1\"\nport = 8080\n\n[database]\n"
        f"host = \"{config.host}\"\nport = {config.port}\n"
        f"name = \"{config.name}\"\nuser = \"{config.user}\"\n",
        encoding="utf-8",
    )


def test_initial_upgrade_creates_exact_tables(db_engine):
    assert set(inspect(db_engine).get_table_names()) == table_names


def test_upgrade_is_idempotent(db_engine):
    assert upgrade_database(db_engine) == "0002"
    assert upgrade_database(db_engine) == "0002"


def test_engine_columns_exist(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO module_types (id, name, category, icon, has_input) VALUES ('type', 'Type', 'test', 'box', false)"))
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-engine', 'Engine')"))
        connection.execute(text("INSERT INTO workers (id, name, status) VALUES ('worker-engine', 'Worker', 'ready')"))
        connection.execute(text("INSERT INTO assets (id, workflow_id, name, status) VALUES ('asset-engine', 'wf-engine', 'Asset', 'pending')"))
        connection.execute(text("INSERT INTO jobs (id, workflow_id, module_id, status) VALUES ('job-running', 'wf-engine', 'module', 'running')"))
        connection.execute(text("INSERT INTO job_assets (job_id, asset_id) VALUES ('job-running', 'asset-engine')"))
        defaults = connection.execute(text(
            "SELECT assets.attempts, workflows.pausing, "
            "jobs.settings, job_assets.output_id, module_types.execution "
            "FROM assets CROSS JOIN workflows CROSS JOIN workers CROSS JOIN jobs "
            "CROSS JOIN job_assets CROSS JOIN module_types "
            "WHERE assets.id = 'asset-engine' AND workflows.id = 'wf-engine' "
            "AND workers.id = 'worker-engine' AND jobs.id = 'job-running' "
            "AND job_assets.job_id = 'job-running' AND module_types.id = 'type'"
        )).mappings().one()

    assert defaults == {
        "attempts": 0,
        "pausing": False,
        "settings": {},
        "output_id": None,
        "execution": "none",
    }
    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO jobs (id, workflow_id, module_id, status) "
                "VALUES ('job-bogus', 'wf-engine', 'module', 'bogus')"
            ))


def test_worker_client_schema(db_engine):
    worker_columns = {column["name"]: column for column in inspect(db_engine).get_columns("workers")}
    assert {"token_hash", "approved", "availability_config", "availability_revision", "client_available", "availability_reason"} <= set(worker_columns)
    assert {"worker_ephemeral_tokens", "worker_control_sessions"} <= set(inspect(db_engine).get_table_names())
    assert {index["name"] for index in inspect(db_engine).get_indexes("worker_ephemeral_tokens")} >= {
        "ix_worker_ephemeral_tokens_worker_id_expires_at"
    }
    assert {index["name"] for index in inspect(db_engine).get_indexes("worker_control_sessions")} >= {
        "ix_worker_control_sessions_worker_id"
    }

    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workers (id, name, status) VALUES ('worker-0011', 'Worker', 'ready')"))
        defaults = connection.execute(text(
            "SELECT token_hash, approved, availability_config, availability_revision, client_available, availability_reason "
            "FROM workers WHERE id = 'worker-0011'"
        )).mappings().one()
        assert defaults == {
            "token_hash": None,
            "approved": True,
            "availability_config": {},
            "availability_revision": 0,
            "client_available": True,
            "availability_reason": "",
        }
        connection.execute(text("UPDATE workers SET status = 'draining' WHERE id = 'worker-0011'"))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE workers SET status = 'unknown' WHERE id = 'worker-0011'"))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
                "VALUES ('invalid-purpose', 'worker-0011', 'x', now() + interval '1 hour')"
            ))

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET token_hash = 'worker-hash' WHERE id = 'worker-0011'"))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO workers (id, name, status, token_hash) "
                "VALUES ('worker-0011-duplicate', 'Duplicate', 'ready', 'worker-hash')"
            ))

    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
            "VALUES ('ephemeral-hash', 'worker-0011', 'presence', now() + interval '1 hour')"
        ))
        connection.execute(text(
            "INSERT INTO worker_control_sessions (id, worker_id, token_hash, expires_at) "
            "VALUES ('control-0011', 'worker-0011', 'control-hash', now() + interval '1 hour')"
        ))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO worker_control_sessions (id, worker_id, token_hash, expires_at) "
                "VALUES ('control-duplicate', 'worker-0011', 'control-hash', now() + interval '1 hour')"
            ))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
                "VALUES ('ephemeral-hash', 'worker-0011', 'presence', now() + interval '1 hour')"
            ))

    with db_engine.begin() as connection:
        triggers = connection.execute(text(
            "SELECT t.tgname FROM pg_trigger AS t "
            "JOIN pg_class AS relation ON relation.oid = t.tgrelid "
            "WHERE relation.relname IN ('worker_ephemeral_tokens', 'worker_control_sessions') "
            "AND NOT t.tgisinternal"
        )).scalars().all()
        assert triggers == []
        connection.execute(text("INSERT INTO workers (id, name, status) VALUES ('worker-0011-cascade', 'Cascade', 'ready')"))
        connection.execute(text(
            "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
            "VALUES ('cascade-ephemeral', 'worker-0011-cascade', 'control_link', now() + interval '1 hour')"
        ))
        connection.execute(text(
            "INSERT INTO worker_control_sessions (id, worker_id, token_hash, expires_at) "
            "VALUES ('cascade-control', 'worker-0011-cascade', 'cascade-control-hash', now() + interval '1 hour')"
        ))
        connection.execute(text("DELETE FROM workers WHERE id = 'worker-0011-cascade'"))
        assert connection.execute(text(
            "SELECT count(*) FROM worker_ephemeral_tokens WHERE worker_id = 'worker-0011-cascade'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM worker_control_sessions WHERE worker_id = 'worker-0011-cascade'"
        )).scalar_one() == 0


def test_users_schema(db_engine):
    tables = set(inspect(db_engine).get_table_names())
    assert {"users", "auth_codes", "auth_failures", "auth_locks", "sessions", "object_shares"} <= tables
    assert "workflow_shares" not in tables
    assert "owner_user_id" in {column["name"] for column in inspect(db_engine).get_columns("workflows")}

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO users (id, email, role) VALUES ('user-invalid', 'invalid@example.test', 'x')"
            ))

    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, email, role) VALUES ('user-schema', 'schema@example.test', 'user')"))
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-schema', 'Schema')"))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('workflow', 'wf-schema', 'user-schema', 'own')"
            ))

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO users (id, email, role) VALUES ('user-duplicate', 'schema@example.test', 'user')"
            ))


def test_users_delete_cascades(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, email, role) VALUES ('user-cascade', 'cascade@example.test', 'user')"))
        connection.execute(text(
            "INSERT INTO workflows (id, name, owner_user_id) VALUES ('wf-cascade', 'Cascade', 'user-cascade')"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', 'wf-cascade', 'user-cascade', 'use')"
        ))
        connection.execute(text(
            "INSERT INTO sessions (id, user_id, token_hash, expires_at) "
            "VALUES ('session-cascade', 'user-cascade', 'hash-cascade', now() + interval '1 hour')"
        ))
        connection.execute(text("DELETE FROM users WHERE id = 'user-cascade'"))
        assert connection.execute(text(
            "SELECT owner_user_id FROM workflows WHERE id = 'wf-cascade'"
        )).scalar_one() is None
        assert connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE user_id = 'user-cascade'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM sessions WHERE user_id = 'user-cascade'"
        )).scalar_one() == 0


def test_users_live_trigger(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, email, role) VALUES ('user-live', 'live@example.test', 'user')"))
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-live', 'Live')"))

    raw_connection = db_engine.raw_connection()
    driver_connection = raw_connection.driver_connection
    try:
        driver_connection.execute("LISTEN marathon_changes")
        driver_connection.commit()

        with db_engine.begin() as connection:
            connection.execute(text("UPDATE users SET display_name = 'Live User' WHERE id = 'user-live'"))
        user_notifications = list(driver_connection.notifies(timeout=1, stop_after=1))
        assert [notification.payload for notification in user_notifications] == ["users"]

        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('workflow', 'wf-live', 'user-live', 'view')"
            ))
        share_notifications = list(driver_connection.notifies(timeout=1, stop_after=1))
        assert [notification.payload for notification in share_notifications] == ["object_shares"]

        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO sessions (id, user_id, token_hash, expires_at) "
                "VALUES ('session-live', 'user-live', 'hash-live', now() + interval '1 hour')"
            ))
        assert list(driver_connection.notifies(timeout=0.2, stop_after=1)) == []
    finally:
        raw_connection.close()


def test_access_schema(db_engine):
    inspector = inspect(db_engine)
    tables = set(inspector.get_table_names())
    assert {"object_shares", "edit_locks", "object_events"} <= tables
    assert "workflow_shares" not in tables

    share_columns = {column["name"]: column for column in inspector.get_columns("object_shares")}
    assert {"object_type", "object_id", "user_id", "access", "updated_at"} == set(share_columns)
    assert share_columns["user_id"]["nullable"] is True
    assert {item["name"] for item in inspector.get_check_constraints("object_shares")} == {
        "ck_object_shares_object_type", "ck_object_shares_access",
    }
    assert {item["name"] for item in inspector.get_indexes("object_shares")} == {
        "ix_object_shares_user_id", "ux_object_shares_target",
    }

    lock_columns = {column["name"] for column in inspector.get_columns("edit_locks")}
    assert lock_columns == {"object_type", "object_id", "user_id", "token_hash", "expires_at", "created_at"}
    assert inspector.get_pk_constraint("edit_locks")["name"] == "pk_edit_locks"
    assert {item["name"] for item in inspector.get_check_constraints("edit_locks")} == {
        "ck_edit_locks_object_type",
    }
    assert inspector.get_pk_constraint("object_events")["constrained_columns"] == ["id"]
    assert {item["name"] for item in inspector.get_indexes("object_events")} == {"ix_object_events_object"}

    share_fk = next(item for item in inspector.get_foreign_keys("object_shares") if item["name"] == "fk_object_shares_user_id_users")
    lock_fk = next(item for item in inspector.get_foreign_keys("edit_locks") if item["name"] == "fk_edit_locks_user_id_users")
    event_fk = next(item for item in inspector.get_foreign_keys("object_events") if item["name"] == "fk_object_events_actor_user_id_users")
    assert share_fk["options"]["ondelete"] == "CASCADE"
    assert lock_fk["options"]["ondelete"] == "CASCADE"
    assert event_fk["options"]["ondelete"] == "SET NULL"

    history_module_id = next(column for column in inspector.get_columns("asset_history") if column["name"] == "module_id")
    assert history_module_id["nullable"] is True
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-history', 'History')"))
        connection.execute(text("INSERT INTO assets (id, workflow_id, name, status) VALUES ('asset-history', 'wf-history', 'History', 'pending')"))
        connection.execute(text(
            "INSERT INTO asset_history (asset_id, kind, text, module_id) "
            "VALUES ('asset-history', 'info', 'created', NULL)"
        ))
        assert connection.execute(text(
            "SELECT module_id FROM asset_history WHERE asset_id = 'asset-history'"
        )).scalar_one() is None
        identity = connection.execute(text(
            "SELECT attidentity FROM pg_attribute "
            "WHERE attrelid = 'object_events'::regclass AND attname = 'id'"
        )).scalar_one()
        assert identity == "d"
        live_triggers = set(connection.execute(text(
            "SELECT tgname FROM pg_trigger "
            "WHERE NOT tgisinternal AND tgrelid = 'object_shares'::regclass"
        )).scalars())
        assert live_triggers == {"marathon_live_object_shares_write", "marathon_live_object_shares_update"}


def test_access_unique_all_share(db_engine):
    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('macro', 'macro-unique', NULL, 'use')"
            ))
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('macro', 'macro-unique', NULL, 'edit')"
            ))


def test_access_user_delete_rules(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO users (id, email, role) VALUES ('user-access-delete', 'access-delete@example.test', 'user')"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('macro', 'macro-delete', 'user-access-delete', 'edit')"
        ))
        connection.execute(text(
            "INSERT INTO edit_locks (object_type, object_id, user_id, token_hash, expires_at) "
            "VALUES ('macro', 'macro-delete', 'user-access-delete', 'hash', now() + interval '1 hour')"
        ))
        connection.execute(text(
            "INSERT INTO object_events (object_type, object_id, actor_user_id, actor_name, text) "
            "VALUES ('macro', 'macro-delete', 'user-access-delete', 'User', 'Edited')"
        ))
        connection.execute(text("DELETE FROM users WHERE id = 'user-access-delete'"))
        assert connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE user_id = 'user-access-delete'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT count(*) FROM edit_locks WHERE user_id = 'user-access-delete'"
        )).scalar_one() == 0
        assert connection.execute(text(
            "SELECT actor_user_id FROM object_events WHERE object_id = 'macro-delete'"
        )).scalar_one() is None

def test_ensure_database_creates_then_reuses(db_config):
    config, password = db_config
    assert ensure_database(config, password) is True
    assert ensure_database(config, password) is False


def test_asset_rejects_invalid_status(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf', 'Workflow')"))
    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(
                text("INSERT INTO assets (id, workflow_id, name, status) VALUES ('a', 'wf', 'Asset', 'bogus')")
            )


def test_deleting_workflow_cascades_to_children(db_engine):
    statements = [
        "INSERT INTO module_types (id, name, category, icon, has_input) VALUES ('type', 'Type', 'test', 'box', false)",
        "INSERT INTO workflows (id, name) VALUES ('wf', 'Workflow')",
        "INSERT INTO workflow_versions (workflow_id, version) VALUES ('wf', 1)",
        "INSERT INTO workflow_modules (workflow_id, version, id, type_id, name, position_x, position_y) VALUES ('wf', 1, 'm1', 'type', 'One', 0, 0), ('wf', 1, 'm2', 'type', 'Two', 1, 1)",
        "INSERT INTO workflow_connections (workflow_id, version, source_module_id, source_output_id, target_module_id) VALUES ('wf', 1, 'm1', 'out', 'm2')",
        "INSERT INTO workers (id, name, status) VALUES ('worker', 'Worker', 'ready')",
        "INSERT INTO assets (id, workflow_id, name, status) VALUES ('asset', 'wf', 'Asset', 'pending')",
        "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id) VALUES ('job', 'wf', 'm1', 'assigned', 'worker')",
        "INSERT INTO job_assets (job_id, asset_id) VALUES ('job', 'asset')",
        "INSERT INTO asset_history (asset_id, kind, text) VALUES ('asset', 'info', 'created')",
        "INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) VALUES ('wf', 'm1', 'job', 'info', 'created')",
    ]
    with db_engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
        connection.execute(text("DELETE FROM workflows WHERE id = 'wf'"))
        for table in (
            "workflow_versions", "workflow_modules", "workflow_connections", "assets",
            "jobs", "job_assets", "asset_history", "log_lines",
        ):
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


def test_read_password_missing_file_raises_config_error(tmp_path):
    missing = tmp_path / "missing.pass"
    with pytest.raises(ConfigError, match="Passwortdatei fehlt:"):
        read_password(missing)


def test_cli_unreachable_database_returns_quick_error(tmp_path, capsys):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = DatabaseConfig(host="127.0.0.1", port=port, name="marathon", user="marathon")
    config_file = tmp_path / "server.toml"
    password_file = tmp_path / "postgres.pass"
    secret = "test-only-secret-do-not-print"
    _write_server_config(config_file, config)
    password_file.write_text(secret, encoding="utf-8")

    started = time.monotonic()
    result = main(["upgrade"], config_file=config_file, password_file=password_file)
    elapsed = time.monotonic() - started
    captured = capsys.readouterr()

    assert result == 1
    assert captured.err.startswith("Fehler: Datenbank nicht erreichbar")
    assert captured.out == ""
    assert secret not in captured.out + captured.err
    assert elapsed < 15


def test_cli_upgrades_test_database(tmp_path, pg_server, capsys):
    config, password = pg_server
    config_file = tmp_path / "server.toml"
    password_file = tmp_path / "postgres.pass"
    _write_server_config(config_file, config)
    password_file.write_text(password, encoding="utf-8")

    result = main(["upgrade"], config_file=config_file, password_file=password_file)
    captured = capsys.readouterr()

    assert result == 0
    assert "Revision 0002" in captured.out
    assert captured.err == ""
    assert password not in captured.out + captured.err


def test_module_help_lists_upgrade():
    result = subprocess.run(
        [sys.executable, "-m", "marathon.server.db", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0
    assert "upgrade" in result.stdout


def test_module_description_defaults_to_empty(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO module_types (id, name, category, icon, has_input) VALUES ('type', 'Type', 'test', 'box', false)"))
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf', 'Workflow')"))
        connection.execute(text("INSERT INTO workflow_versions (workflow_id, version) VALUES ('wf', 1)"))
        connection.execute(text("INSERT INTO workflow_modules (workflow_id, version, id, type_id, name, position_x, position_y) VALUES ('wf', 1, 'm1', 'type', 'One', 0, 0)"))
        description = connection.execute(text("SELECT description FROM workflow_modules")).scalar_one()
    assert description == ""


def test_workflow_schedule_columns(db_engine):
    columns = {column["name"] for column in inspect(db_engine).get_columns("workflows")}

    assert {
        "schedule_every", "schedule_unit", "schedule_start", "next_run_at", "schedule_waiting", "run_started_at"
    } <= columns
    assert {"schedule_waiting", "run_started_at"} <= columns
    assert "scheduled_active" not in columns
    watch_columns = {column["name"] for column in inspect(db_engine).get_columns("watch_modules")}
    assert "last_scan_at" in watch_columns
    assert "priority" not in columns


def test_schedule_constraints(db_engine):
    from datetime import datetime, timezone

    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    next_run = datetime(2025, 1, 2, tzinfo=timezone.utc)
    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(
                text("INSERT INTO workflows (id, name, schedule_every) VALUES ('partial', 'Partial', 1)")
            )

    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO workflows "
                    "(id, name, schedule_every, schedule_unit, schedule_start, next_run_at) "
                    "VALUES ('invalid-unit', 'Invalid unit', 1, 'years', :start, :next_run)"
                ),
                {"start": start, "next_run": next_run},
            )

    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workflows "
                "(id, name, schedule_every, schedule_unit, schedule_start, next_run_at) "
                "VALUES ('valid-schedule', 'Valid schedule', 1, 'days', :start, :next_run)"
            ),
            {"start": start, "next_run": next_run},
        )
        assert connection.execute(
            text("SELECT schedule_unit FROM workflows WHERE id = 'valid-schedule'")
        ).scalar_one() == "days"


def test_watch_tables_cascade(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-watch', 'Watch')"))
        connection.execute(text(
            "INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) "
            "VALUES ('wf-watch', 'watch', '2025-01-01T00:00:00+00:00')"
        ))
        connection.execute(text(
            "INSERT INTO watch_files "
            "(workflow_id, module_id, path, size, mtime_ns, stable_since) "
            "VALUES ('wf-watch', 'watch', '/input/file', 10, 20, '2025-01-01T00:00:00+00:00')"
        ))
        connection.execute(text("DELETE FROM workflows WHERE id = 'wf-watch'"))
        for table in ("watch_modules", "watch_files"):
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


def test_watch_file_asset_set_null(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-watch', 'Watch')"))
        connection.execute(text(
            "INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) "
            "VALUES ('wf-watch', 'watch', '2025-01-01T00:00:00+00:00')"
        ))
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('asset-watch', 'wf-watch', 'Asset', 'pending')"
        ))
        connection.execute(text(
            "INSERT INTO watch_files "
            "(workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id) "
            "VALUES ('wf-watch', 'watch', '/input/file', 10, 20, "
            "'2025-01-01T00:00:00+00:00', 'asset-watch')"
        ))
        connection.execute(text("DELETE FROM assets WHERE id = 'asset-watch'"))
        assert connection.execute(text(
            "SELECT asset_id FROM watch_files WHERE workflow_id = 'wf-watch' "
            "AND module_id = 'watch' AND path = '/input/file'"
        )).scalar_one() is None



def test_workflows_deleted_at_is_nullable_timezone_aware(db_engine):
    deleted_at = next(
        column for column in inspect(db_engine).get_columns("workflows")
        if column["name"] == "deleted_at"
    )
    assert deleted_at["nullable"] is True
    assert isinstance(deleted_at["type"], DateTime)
    assert deleted_at["type"].timezone is True


def test_only_watchfolder_macro_is_unarchived(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO macros (id, current_version, archived_at)
            VALUES ('watchfolder', 1, NULL), ('other-archived', 1, now())
            ON CONFLICT (id) DO UPDATE SET archived_at = EXCLUDED.archived_at
        """))
        connection.execute(text(
            "UPDATE macros SET updated_at = now() - interval '1 day' WHERE id = 'watchfolder'"
        ))
        previous_updated_at = connection.execute(text(
            "SELECT updated_at FROM macros WHERE id = 'watchfolder'"
        )).scalar_one()
        archived_at = dict(connection.execute(text(
            "SELECT id, archived_at FROM macros WHERE id IN ('watchfolder', 'other-archived')"
        )).all())
        current_updated_at = connection.execute(text(
            "SELECT updated_at FROM macros WHERE id = 'watchfolder'"
        )).scalar_one()

    assert archived_at["watchfolder"] is None
    assert archived_at["other-archived"] is not None
    assert current_updated_at == previous_updated_at


def test_base_migration_cannot_be_downgraded():
    from importlib import import_module

    migration = import_module("marathon.server.db.migrations.versions.0001_initial")
    with pytest.raises(RuntimeError, match=r"^Die Basis-Migration lässt sich nicht zurücknehmen\.$"):
        migration.downgrade()
