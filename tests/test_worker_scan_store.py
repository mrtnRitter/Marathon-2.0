"""Persistence tests for worker scan requests."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from api_worker_helpers import _worker
from api_worker_helpers import _workflow
from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.config import EngineConfig
from marathon.server.db.worker_scan_requests import (
    accept_scan_page,
    abort_scan_request,
    create_scan_request,
    delete_scan_request,
    has_open_scan_request,
    open_scan_requests,
    record_scan_error,
    record_scan_heartbeat,
    scan_request_timeout_s,
    take_scan_requests,
)

def _workflow_id(db_engine):
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow_id})
    return workflow_id

def _settings(path="/watch"):
    return {"path": {"location": "local", "worker_id": "worker-1", "path": path}, "include": " MXF, .Mov, mxf ", "exclude": " .TMP ", "wait_s": 5, "recursive": True}

def _create(connection, workflow_id, *, worker_id="worker-1", module_id="watch", settings=None, now=None):
    request_now = now or datetime.now(timezone.utc)
    actual = settings if settings is not None else _settings()
    request_id = create_scan_request(connection, worker_id, workflow_id, module_id, "Watch", request_now, actual, request_now)
    connection.execute(text("UPDATE workflow_modules SET settings = :settings WHERE workflow_id = :id AND id = 'watch'").bindparams(bindparam("settings", type_=JSONB)), {"id": workflow_id, "settings": actual})
    if module_id == "watch":
        connection.execute(text("INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) VALUES (:id, 'watch', :now) ON CONFLICT DO NOTHING"), {"id": workflow_id, "now": request_now})
    return request_id

def test_create_and_open_scan_request(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        request_id = _create(connection, workflow_id, now=now)
        assert request_id.startswith("scr_")
        assert has_open_scan_request(connection, workflow_id, "watch", now)
        row = connection.execute(text("SELECT expires_at, next_scan_at, settings FROM worker_scan_requests WHERE id = :id"), {"id": request_id}).mappings().one()
        assert row["expires_at"] == now + timedelta(seconds=scan_request_timeout_s)
        assert row["next_scan_at"] == now and row["settings"] == _settings()
        expired_id = _create(connection, workflow_id, module_id="expired", now=now)
        connection.execute(text("UPDATE worker_scan_requests SET expires_at = :expires_at WHERE id = :id"), {"id": expired_id, "expires_at": now - timedelta(seconds=1)})
        assert not has_open_scan_request(connection, workflow_id, "expired", now)

def test_take_normalizes_extensions_and_marks_oldest_first(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        older = _create(connection, workflow_id, now=now - timedelta(seconds=2))
        newer = _create(connection, workflow_id, module_id="watch-2", now=now - timedelta(seconds=1))
        connection.execute(text("UPDATE worker_scan_requests SET created_at = :created_at WHERE id = :id"), {"id": older, "created_at": now - timedelta(seconds=2)})
        connection.execute(text("UPDATE worker_scan_requests SET created_at = :created_at WHERE id = :id"), {"id": newer, "created_at": now - timedelta(seconds=1)})
        requests = take_scan_requests(connection, "worker-1", now)
        assert [item["id"] for item in requests] == [older, newer]
        assert requests[0] == {"id": older, "path": "/watch", "recursive": True, "include": [".mxf", ".mov"], "exclude": [".tmp"]}
        assert take_scan_requests(connection, "worker-1", now) == []
        assert connection.execute(text("SELECT picked_at FROM worker_scan_requests WHERE id = :id"), {"id": older}).scalar_one() == now

def test_take_marks_scan_running_and_does_not_return_it_again(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        request_id = _create(connection, workflow_id, now=now)
        requests = take_scan_requests(connection, "worker-1", now)
        assert [item["id"] for item in requests] == [request_id]
        state = connection.execute(text("SELECT scan_state FROM worker_scan_requests WHERE id = :id"), {"id": request_id}).scalar_one()
        assert state == "running"
        assert take_scan_requests(connection, "worker-1", now) == []


def test_take_skips_invalid_foreign_and_expired_requests(db_engine):
    _worker(db_engine)
    _worker(db_engine, "worker-2")
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        _create(connection, workflow_id, now=now)
        invalid = _create(connection, workflow_id, module_id="invalid", settings={}, now=now)
        foreign = _create(connection, workflow_id, worker_id="worker-2", module_id="foreign", now=now)
        expired = _create(connection, workflow_id, module_id="expired", now=now - timedelta(seconds=61))
        assert len(take_scan_requests(connection, "worker-1", now)) == 1
        picked = dict(connection.execute(text("SELECT id, picked_at FROM worker_scan_requests WHERE id IN (:a, :b, :c)"), {"a": invalid, "b": foreign, "c": expired}).all())
        assert picked == {invalid: now, foreign: None, expired: None}

def test_accept_scan_pages_updates_sequence_and_is_idempotent(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    files = [{"path": "/watch/a.mxf", "size": 1, "mtime_ns": 2}]
    with db_engine.begin() as connection:
        request_id = _create(connection, workflow_id, now=now)
        assert accept_scan_page(connection, request_id, "worker-1", 0, files, False, now) == "ok"
        assert accept_scan_page(connection, request_id, "worker-1", 0, files, False, now) == "ok"
        assert accept_scan_page(connection, request_id, "worker-1", 2, [], False, now) == "gap"
        assert connection.execute(text("SELECT scan_state, next_seq FROM worker_scan_requests WHERE id = :id"), {"id": request_id}).one() == ("aborted", 1)
        assert record_scan_heartbeat(connection, request_id, "worker-1", now) == "inactive"
        assert record_scan_error(connection, request_id, "worker-1", "ignored", now) == "inactive"
        assert accept_scan_page(connection, "scr_missing", "worker-1", 0, [], False, now) == "unknown"
        assert accept_scan_page(connection, request_id, "worker-2", 0, [], False, now) == "unknown"
        assert accept_scan_page(connection, request_id, "worker-1", 0, [], False, now) == "inactive"

def test_scan_heartbeat_and_error_abort_states(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        heartbeat_id = _create(connection, workflow_id, module_id="heartbeat", now=now)
        assert record_scan_heartbeat(connection, heartbeat_id, "worker-1", now) == "ok"
        assert connection.execute(text("SELECT scan_state, last_heartbeat_at FROM worker_scan_requests WHERE id = :id"), {"id": heartbeat_id}).one() == ("running", now)
        error_id = _create(connection, workflow_id, module_id="error", now=now)
        assert record_scan_error(connection, error_id, "worker-1", "unreadable", now) == "ok"
        assert connection.execute(text("SELECT scan_state, error FROM worker_scan_requests WHERE id = :id"), {"id": error_id}).one() == ("aborted", "unreadable")
        assert record_scan_error(connection, "scr_missing", "worker-1", "ignored", now) == "unknown"

def test_abort_scan_request_records_reason(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        request_id = _create(connection, workflow_id, now=now)
        request = connection.execute(text("SELECT * FROM worker_scan_requests WHERE id = :id FOR UPDATE"), {"id": request_id}).mappings().one()
        abort_scan_request(connection, request, "cancelled", now)
        state = connection.execute(text("SELECT scan_state FROM worker_scan_requests WHERE id = :id"), {"id": request_id}).scalar_one()
        log = connection.execute(text("SELECT text FROM log_lines WHERE workflow_id = :id AND module_id = 'watch'"), {"id": workflow_id}).scalar_one()
        assert state == "aborted" and log == "cancelled"

def test_open_scan_requests_include_all_states_and_context_in_order(db_engine):
    _worker(db_engine, name="Scanner", status="draining")
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        expired = _create(connection, workflow_id, module_id="expired", now=now - timedelta(seconds=2))
        aborted = _create(connection, workflow_id, module_id="aborted", now=now - timedelta(seconds=2))
        running = _create(connection, workflow_id, module_id="running", now=now - timedelta(seconds=3))
        completed = _create(connection, workflow_id, module_id="completed", now=now)
        ordered_rows = (
            (expired, "scr-a", now - timedelta(seconds=2)),
            (aborted, "scr-b", now - timedelta(seconds=2)),
            (running, "scr-c", now - timedelta(seconds=3)),
            (completed, "scr-d", now),
        )
        for old_id, new_id, created_at in ordered_rows:
            connection.execute(
                text("UPDATE worker_scan_requests SET id = :new_id, created_at = :created_at WHERE id = :old_id"),
                {"new_id": new_id, "created_at": created_at, "old_id": old_id},
            )
        connection.execute(
            text("UPDATE worker_scan_requests SET scan_state = 'aborted', expires_at = :expired WHERE id = 'scr-a'"),
            {"expired": now - timedelta(seconds=1)},
        )
        connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'aborted' WHERE id = 'scr-b'"))
        connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'running' WHERE id = 'scr-c'"))
        connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'completed' WHERE id = 'scr-d'"))
        connection.execute(text("UPDATE workflows SET paused = true, pausing = true WHERE id = :id"), {"id": workflow_id})

        rows = open_scan_requests(connection)
        assert [row["id"] for row in rows] == ["scr-c", "scr-a", "scr-b", "scr-d"]
        assert [row["scan_state"] for row in rows] == ["running", "aborted", "aborted", "completed"]
        for row in rows:
            assert row["worker_name"] == "Scanner"
            assert row["worker_status"] == "draining"
            assert row["active"] is True
            assert row["paused"] is True and row["pausing"] is True
            assert row["deleted_at"] is None

        delete_scan_request(connection, "scr-a")
        assert connection.execute(text("SELECT id FROM worker_scan_requests WHERE id = 'scr-a'")).scalar_one_or_none() is None


def test_scan_page_limit_uses_engine_config():
    assert EngineConfig(scan_page_files=1234).scan_page_files == 1234
