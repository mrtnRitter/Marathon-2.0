"""Worker filesystem request polling and result API tests."""

from datetime import datetime, timedelta, timezone
from time import monotonic

import pytest
from sqlalchemy import text

from api_worker_helpers import _headers, _worker, api_client
from marathon.server.db.worker_fs_requests import (
    create_fs_request,
    read_fs_request,
)


def _create_request(db_engine, worker_id="worker-1", *, now=None, path=r"C:\Ingest"):
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        return create_fs_request(
            connection, worker_id, path, True, now or datetime.now(timezone.utc)
        )


def _poll(api_client, worker_id="worker-1"):
    return api_client.post(
        "/api/v1/worker/poll",
        headers=_headers(worker_id),
        json={"worker_id": worker_id, "availability_revision": 0},
    )


def test_poll_returns_fs_once_and_immediately(api_client, db_engine):
    request_id = _create_request(db_engine)

    started = monotonic()
    response = _poll(api_client)
    assert response.status_code == 200
    assert response.json()["fs"] == [{
        "id": request_id, "path": r"C:\Ingest", "include_files": True,
    }]
    assert monotonic() - started < 0.8

    response = _poll(api_client)
    assert response.status_code == 200
    assert "fs" not in response.json()


def test_poll_does_not_return_expired_fs_request(api_client, db_engine):
    request_id = _create_request(db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE worker_fs_requests SET expires_at = :expires_at WHERE id = :id"),
            {"id": request_id, "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)},
        )

    response = _poll(api_client)
    assert response.status_code == 200
    assert "fs" not in response.json()


def test_poll_does_not_return_another_workers_fs_request(api_client, db_engine):
    _worker(db_engine)
    request_id = _create_request(db_engine, "worker-2")

    response = _poll(api_client)
    assert response.status_code == 200
    assert "fs" not in response.json()
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT picked_at FROM worker_fs_requests WHERE id = :id"),
            {"id": request_id},
        ).scalar_one() is None


def test_unapproved_worker_does_not_receive_fs_request(api_client, db_engine):
    _worker(db_engine, approved=False)
    with db_engine.begin() as connection:
        request_id = create_fs_request(
            connection, "worker-1", r"C:\Ingest", True, datetime.now(timezone.utc)
        )

    response = _poll(api_client)
    assert response.status_code == 200
    assert "fs" not in response.json()
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT picked_at FROM worker_fs_requests WHERE id = :id"),
            {"id": request_id},
        ).scalar_one() is None


def test_fs_result_is_stored_once(api_client, db_engine):
    request_id = _create_request(db_engine)
    result = {"path": r"C:\Ingest", "parent": "", "entries": [], "total_count": 0, "truncated": False}

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"result": result},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    with db_engine.connect() as connection:
        stored = read_fs_request(connection, request_id)
    assert stored["worker_id"] == "worker-1"
    assert stored["result"] == result
    assert stored["error"] is None
    assert stored["expires_at"] > datetime.now(timezone.utc)

    repeated = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"result": result},
    )
    assert repeated.status_code == 404
    assert repeated.json() == {"detail": "Anfrage unbekannt"}


def test_fs_result_rejects_a_foreign_worker(api_client, db_engine):
    _worker(db_engine)
    request_id = _create_request(db_engine, "worker-2")

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers("worker-1"),
        json={"result": {}},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Anfrage unbekannt"}


def test_fs_result_rejects_an_expired_request(api_client, db_engine):
    request_id = _create_request(db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE worker_fs_requests SET expires_at = :expires_at WHERE id = :id"),
            {"id": request_id, "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)},
        )

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"result": {}},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Anfrage unbekannt"}


@pytest.mark.parametrize("body", [
    {},
    {"result": {}, "error": "busy"},
    {"error": "unknown"},
    {"result": []},
])
def test_fs_result_rejects_invalid_body(api_client, db_engine, body):
    request_id = _create_request(db_engine)

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json=body,
    )
    assert response.status_code == 422


def test_fs_result_accepts_a_known_error_kind(api_client, db_engine):
    request_id = _create_request(db_engine)

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"error": "busy"},
    )
    assert response.status_code == 200
    with db_engine.connect() as connection:
        stored = read_fs_request(connection, request_id)
    assert stored["error"] == "busy"
    assert stored["result"] is None


def test_purge_fs_requests_removes_old_rows_only(db_engine):
    from marathon.server.db.worker_fs_requests import purge_fs_requests

    _worker(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        old_id = create_fs_request(connection, "worker-1", r"C:\Old", False, now)
        new_id = create_fs_request(connection, "worker-1", r"C:\New", False, now)
        connection.execute(
            text("UPDATE worker_fs_requests SET created_at = :created_at WHERE id = :id"),
            {"id": old_id, "created_at": now - timedelta(seconds=61)},
        )
        connection.execute(
            text("UPDATE worker_fs_requests SET created_at = :created_at WHERE id = :id"),
            {"id": new_id, "created_at": now - timedelta(seconds=59)},
        )
        assert purge_fs_requests(connection, now) == 1
        remaining = set(connection.execute(
            text("SELECT id FROM worker_fs_requests")
        ).scalars())

    assert remaining == {new_id}
