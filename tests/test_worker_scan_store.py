"""Persistence tests for worker scan requests."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from api_worker_helpers import _worker
from marathon.server.db.workflow_writes import create_workflow
from marathon.server.db.worker_scan_requests import (
    create_scan_request,
    delete_scan_request,
    finished_scan_requests,
    has_open_scan_request,
    scan_request_timeout_s,
    store_scan_result,
    take_scan_requests,
)


def _workflow_id(db_engine):
    with db_engine.begin() as connection:
        return create_workflow(connection, "Scan Store", "")


def _settings(path="/watch"):
    return {
        "path": {"location": "local", "worker_id": "worker-1", "path": path},
        "include": " MXF, .Mov, mxf ",
        "exclude": " .TMP ",
        "wait_s": 5,
        "recursive": True,
    }


def _create(connection, workflow_id, *, worker_id="worker-1", module_id="watch", settings=None, now=None):
    request_now = now or datetime.now(timezone.utc)
    return create_scan_request(
        connection, worker_id, workflow_id, module_id, "Watch", request_now,
        settings if settings is not None else _settings(), request_now,
    )


def test_create_and_open_scan_request(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        request_id = _create(connection, workflow_id, now=now)
        assert request_id.startswith("scr_")
        assert has_open_scan_request(connection, workflow_id, "watch", now)
        row = connection.execute(
            text("SELECT expires_at, next_scan_at, settings FROM worker_scan_requests WHERE id = :id"),
            {"id": request_id},
        ).mappings().one()
        assert row["expires_at"] == now + timedelta(seconds=scan_request_timeout_s)
        assert row["next_scan_at"] == now
        assert row["settings"] == _settings()
        assert store_scan_result(connection, request_id, "worker-1", now, [], None)
        assert not has_open_scan_request(connection, workflow_id, "watch", now)
        expired_id = _create(connection, workflow_id, module_id="expired", now=now)
        connection.execute(
            text("UPDATE worker_scan_requests SET expires_at = :expires_at WHERE id = :id"),
            {"id": expired_id, "expires_at": now - timedelta(seconds=1)},
        )
        assert not has_open_scan_request(connection, workflow_id, "expired", now)


def test_take_normalizes_extensions_and_marks_oldest_first(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        older = _create(connection, workflow_id, now=now - timedelta(seconds=2))
        newer = _create(connection, workflow_id, module_id="watch-2", now=now - timedelta(seconds=1))
        connection.execute(
            text("UPDATE worker_scan_requests SET created_at = :created_at WHERE id = :id"),
            {"id": older, "created_at": now - timedelta(seconds=2)},
        )
        connection.execute(
            text("UPDATE worker_scan_requests SET created_at = :created_at WHERE id = :id"),
            {"id": newer, "created_at": now - timedelta(seconds=1)},
        )
        requests = take_scan_requests(connection, "worker-1", now)
        assert [item["id"] for item in requests] == [older, newer]
        assert requests[0] == {
            "id": older,
            "path": "/watch",
            "recursive": True,
            "include": [".mxf", ".mov"],
            "exclude": [".tmp"],
        }
        assert take_scan_requests(connection, "worker-1", now) == []
        picked = connection.execute(
            text("SELECT picked_at FROM worker_scan_requests WHERE id = :id"), {"id": older}
        ).scalar_one()
        assert picked == now


def test_take_skips_invalid_foreign_and_expired_requests(db_engine):
    _worker(db_engine)
    _worker(db_engine, "worker-2")
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        valid_id = _create(connection, workflow_id, now=now)
        invalid_id = _create(connection, workflow_id, module_id="invalid", settings={}, now=now)
        foreign_id = _create(connection, workflow_id, worker_id="worker-2", module_id="foreign", now=now)
        expired_id = _create(connection, workflow_id, module_id="expired", now=now - timedelta(seconds=61))
        results = take_scan_requests(connection, "worker-1", now)
        assert [item["id"] for item in results] == [valid_id]
        picked = dict(connection.execute(
            text("SELECT id, picked_at FROM worker_scan_requests WHERE id IN (:invalid, :foreign, :expired)"),
            {"invalid": invalid_id, "foreign": foreign_id, "expired": expired_id},
        ).all())
        assert picked == {invalid_id: now, foreign_id: None, expired_id: None}


def test_store_result_rejects_foreign_expired_and_duplicate(db_engine):
    _worker(db_engine)
    _worker(db_engine, "worker-2")
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        request_id = _create(connection, workflow_id, now=now)
        expired_id = _create(connection, workflow_id, module_id="expired", now=now - timedelta(seconds=61))
        assert not store_scan_result(connection, request_id, "worker-2", now, [], None)
        assert not store_scan_result(connection, expired_id, "worker-1", now, [], None)
        assert store_scan_result(connection, request_id, "worker-1", now, [{"path": "/a", "size": 1, "mtime_ns": 2}], None)
        assert not store_scan_result(connection, request_id, "worker-1", now, [], None)
        row = connection.execute(
            text("SELECT result, error FROM worker_scan_requests WHERE id = :id"), {"id": request_id}
        ).mappings().one()
        assert row["result"] == {"files": [{"path": "/a", "size": 1, "mtime_ns": 2}]}
        assert row["error"] is None


def test_finished_scan_requests_include_result_error_and_expiry(db_engine):
    _worker(db_engine)
    workflow_id = _workflow_id(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        result_id = _create(connection, workflow_id, module_id="result", now=now - timedelta(seconds=3))
        error_id = _create(connection, workflow_id, module_id="error", now=now - timedelta(seconds=2))
        expired_id = _create(connection, workflow_id, module_id="expired", now=now - timedelta(seconds=61))
        for request_id, offset in ((result_id, 3), (error_id, 2), (expired_id, 1)):
            connection.execute(
                text("UPDATE worker_scan_requests SET created_at = :created_at WHERE id = :id"),
                {"id": request_id, "created_at": now - timedelta(seconds=offset)},
            )
        assert store_scan_result(connection, result_id, "worker-1", now, [], None)
        assert store_scan_result(connection, error_id, "worker-1", now, None, "unreadable")
        rows = finished_scan_requests(connection, now)
        assert [row["id"] for row in rows] == [result_id, error_id, expired_id]
        assert rows[0]["result"] == {"files": []}
        assert rows[1]["error"] == "unreadable"
        assert rows[2]["expires_at"] <= now
        assert set(rows[0]) == {
            "id", "worker_id", "workflow_id", "module_id", "module_name", "next_scan_at",
            "settings", "created_at", "expires_at", "picked_at", "result", "error",
        }
        delete_scan_request(connection, expired_id)
        assert connection.execute(
            text("SELECT id FROM worker_scan_requests WHERE id = :id"), {"id": expired_id}
        ).scalar_one_or_none() is None
