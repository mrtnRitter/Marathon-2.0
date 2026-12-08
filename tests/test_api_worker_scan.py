"""Worker scan request polling and result API tests."""

from datetime import datetime, timedelta, timezone
from time import monotonic

import pytest
from sqlalchemy import text

from api_worker_helpers import _headers, _worker, _workflow, api_client
from marathon.server.db.worker_scan_requests import create_scan_request


def _settings():
    return {
        "path": {"location": "local", "worker_id": "worker-1", "path": "/watch"},
        "include": "mxf",
        "exclude": "tmp",
        "wait_s": 5,
        "recursive": True,
    }


def _create_request(db_engine, *, worker_id="worker-1", module_id="watch", expires_in_s=60):
    _worker(db_engine, worker_id)
    workflow_id = _workflow(db_engine)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        request_id = create_scan_request(
            connection, worker_id, workflow_id, module_id, "Watch", now, _settings(), now
        )
        if expires_in_s != 60:
            connection.execute(
                text("UPDATE worker_scan_requests SET expires_at = :expires_at WHERE id = :id"),
                {"id": request_id, "expires_at": now + timedelta(seconds=expires_in_s)},
            )
    return request_id


def _poll(api_client, worker_id="worker-1"):
    return api_client.post(
        "/api/v1/worker/poll",
        headers=_headers(worker_id),
        json={"worker_id": worker_id, "availability_revision": 0},
    )


def _post_result(api_client, request_id, payload, worker_id="worker-1"):
    return api_client.post(
        f"/api/v1/worker/scan-requests/{request_id}/result",
        headers=_headers(worker_id),
        json=payload,
    )


def test_poll_returns_scan_immediately_and_omits_empty_scan(api_client, db_engine):
    request_id = _create_request(db_engine)
    started = monotonic()
    response = _poll(api_client)
    assert response.status_code == 200
    assert response.json()["scan"] == [{
        "id": request_id,
        "path": "/watch",
        "recursive": True,
        "include": [".mxf"],
        "exclude": [".tmp"],
    }]
    assert monotonic() - started < 0.8

    empty = _poll(api_client)
    assert empty.status_code == 200
    assert "scan" not in empty.json()


def test_scan_result_stores_files(api_client, db_engine):
    request_id = _create_request(db_engine)
    files = [{"path": "/watch/one.mxf", "size": 42, "mtime_ns": -7}]
    response = _post_result(api_client, request_id, {"files": files})
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    with db_engine.connect() as connection:
        row = connection.execute(
            text("SELECT result, error FROM worker_scan_requests WHERE id = :id"), {"id": request_id}
        ).mappings().one()
    assert row["result"] == {"files": files}
    assert row["error"] is None


def test_scan_result_trims_and_stores_error(api_client, db_engine):
    request_id = _create_request(db_engine)
    response = _post_result(api_client, request_id, {"error": "  unreadable  "})
    assert response.status_code == 200
    with db_engine.connect() as connection:
        row = connection.execute(
            text("SELECT result, error FROM worker_scan_requests WHERE id = :id"), {"id": request_id}
        ).mappings().one()
    assert row["result"] is None
    assert row["error"] == "unreadable"


@pytest.mark.parametrize("payload", [
    [],
    {},
    {"files": [], "error": "bad"},
    {"files": "not a list"},
    {"files": [{}]},
    {"files": [{"path": "", "size": 0, "mtime_ns": 0}]},
    {"files": [{"path": "x" * 4097, "size": 0, "mtime_ns": 0}]},
    {"files": [{"path": "/a", "size": True, "mtime_ns": 0}]},
    {"files": [{"path": "/a", "size": -1, "mtime_ns": 0}]},
    {"files": [{"path": "/a", "size": 0, "mtime_ns": False}]},
    {"files": [{"path": "/a", "size": 0, "mtime_ns": 0, "other": 1}]},
    {"files": [None]},
    {"files": [{} for _ in range(100_001)]},
    {"error": "   "},
    {"error": "x" * 501},
    {"error": 1},
    {"files": [], "extra": True},
])
def test_scan_result_rejects_invalid_payload(api_client, db_engine, payload):
    request_id = _create_request(db_engine)
    response = _post_result(api_client, request_id, payload)
    assert response.status_code == 422
    assert response.json() == {"detail": "Ungültiges Anfrageergebnis"}


def test_scan_result_returns_not_found_for_unknown_foreign_expired_or_answered(api_client, db_engine):
    _worker(db_engine)
    unknown = _post_result(api_client, "scr_unknown", {"files": []})
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Anfrage unbekannt"}

    _worker(db_engine, "worker-2")
    foreign_id = _create_request(db_engine, worker_id="worker-2")
    foreign = _post_result(api_client, foreign_id, {"files": []})
    assert foreign.status_code == 404
    assert foreign.json() == {"detail": "Anfrage unbekannt"}

    expired_id = _create_request(db_engine, module_id="expired", expires_in_s=-1)
    expired = _post_result(api_client, expired_id, {"files": []})
    assert expired.status_code == 404
    assert expired.json() == {"detail": "Anfrage unbekannt"}

    answered_id = _create_request(db_engine, module_id="answered")
    assert _post_result(api_client, answered_id, {"files": []}).status_code == 200
    repeated = _post_result(api_client, answered_id, {"files": []})
    assert repeated.status_code == 404
    assert repeated.json() == {"detail": "Anfrage unbekannt"}
