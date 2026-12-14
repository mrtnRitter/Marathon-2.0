"""Worker filesystem request polling and result API tests."""

from datetime import datetime, timedelta, timezone
from time import monotonic

import pytest
from sqlalchemy import text

from api_worker_helpers import _headers, _worker, api_client
from marathon.server.db.share_checks import request_share_check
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
        "id": request_id, "path": r"C:\Ingest", "include_files": True, "purpose": "listing",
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


def test_poll_returns_share_check_purpose(api_client, db_engine):
    _worker(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        share_check_id = create_fs_request(connection, "worker-1", r"C:\Share", False, now)
        connection.execute(
            text("UPDATE worker_fs_requests SET purpose = 'share_check', share_key = :share_key WHERE id = :id"),
            {"share_key": r"\\server\share", "id": share_check_id},
        )
        listing_id = "fsr_listing"
        connection.execute(
            text(
                "INSERT INTO worker_fs_requests (id, worker_id, path, include_files, expires_at, purpose, share_key) "
                "VALUES (:id, 'worker-1', :path, false, :expires_at, 'listing', NULL)"
            ),
            {"id": listing_id, "path": r"C:\Other", "expires_at": now + timedelta(seconds=10)},
        )

    response = _poll(api_client)
    assert response.status_code == 200
    requests = {item["id"]: item for item in response.json()["fs"]}
    assert requests[share_check_id]["purpose"] == "share_check"
    assert requests[listing_id]["purpose"] == "listing"


def _create_share_check(db_engine, *, now):
    _worker(db_engine)
    with db_engine.begin() as connection:
        assert request_share_check(
            connection, "worker-1", r"\\server\share", "/mnt/share", now
        )
        return connection.execute(
            text("SELECT id FROM worker_fs_requests WHERE worker_id = 'worker-1' AND purpose = 'share_check'")
        ).scalar_one()


def test_share_check_result_marks_share_reachable(api_client, db_engine, monkeypatch):
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    request_id = _create_share_check(db_engine, now=now)
    monkeypatch.setattr("marathon.server.api.worker._utc_now", lambda: now)

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"result": {"ok": True}},
    )
    assert response.status_code == 200
    with db_engine.connect() as connection:
        row = connection.execute(
            text("SELECT reachable, checked_at, expires_at FROM worker_share_reachability "
                 "WHERE worker_id = 'worker-1' AND share_key = :share_key"),
            {"share_key": r"\\server\share"},
        ).mappings().one()
        assert connection.execute(
            text("SELECT count(*) FROM worker_fs_requests WHERE id = :id"), {"id": request_id}
        ).scalar_one() == 0
    assert row["reachable"] is True
    assert row["checked_at"] == now
    assert row["expires_at"] == now + timedelta(seconds=300)


def test_share_check_error_marks_share_unreachable(api_client, db_engine, monkeypatch):
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    request_id = _create_share_check(db_engine, now=now)
    monkeypatch.setattr("marathon.server.api.worker._utc_now", lambda: now)

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"error": "not_found"},
    )
    assert response.status_code == 200
    with db_engine.connect() as connection:
        row = connection.execute(
            text("SELECT reachable FROM worker_share_reachability WHERE worker_id = 'worker-1' "
                 "AND share_key = :share_key"),
            {"share_key": r"\\server\share"},
        ).scalar_one()
        assert connection.execute(
            text("SELECT count(*) FROM worker_fs_requests WHERE id = :id"), {"id": request_id}
        ).scalar_one() == 0
    assert row is False


def test_share_check_busy_does_not_update_reachability(api_client, db_engine, monkeypatch):
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    request_id = _create_share_check(db_engine, now=now)
    monkeypatch.setattr("marathon.server.api.worker._utc_now", lambda: now)

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"error": "busy"},
    )
    assert response.status_code == 200
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM worker_share_reachability WHERE worker_id = 'worker-1'")
        ).scalar_one() == 0
        assert connection.execute(
            text("SELECT count(*) FROM worker_fs_requests WHERE id = :id"), {"id": request_id}
        ).scalar_one() == 0


def test_expired_share_check_result_is_rejected_without_cache(api_client, db_engine, monkeypatch):
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    request_id = _create_share_check(db_engine, now=now)
    monkeypatch.setattr("marathon.server.api.worker._utc_now", lambda: now)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE worker_fs_requests SET expires_at = :now WHERE id = :id"),
            {"now": now, "id": request_id},
        )

    response = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"result": {"ok": True}},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Anfrage unbekannt"}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM worker_share_reachability WHERE worker_id = 'worker-1'")
        ).scalar_one() == 0



def test_worker_fs_accepts_denied_share_login_error(api_client, db_engine):
    request_id = _create_request(db_engine)
    response = _poll(api_client)
    assert response.status_code == 200

    result = api_client.post(
        f"/api/v1/worker/fs-requests/{request_id}/result",
        headers=_headers(),
        json={"error": "denied"},
    )

    assert result.status_code == 200
    with db_engine.connect() as connection:
        assert read_fs_request(connection, request_id)["error"] == "denied"
