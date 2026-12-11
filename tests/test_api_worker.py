"""Worker protocol and registration API tests."""

import os
import stat
from datetime import timedelta

from sqlalchemy import text

from api_worker_helpers import (
    api_client,
    _default_availability,
    _headers,
    _job,
    _row,
    _worker,
    headers,
    now,
    server_headers,
)


def test_token_identity_must_match_every_worker_route(api_client, db_engine):
    _worker(db_engine, "worker-1")
    _worker(db_engine, "worker-2")
    mismatch = {"detail": "Worker-Token gehört zu einem anderen Worker"}
    register = api_client.post("/api/v1/worker/register", headers=headers, json={
        "worker_id": "worker-2", "name": "Worker", "client_version": "3.1",
        "capabilities": [], "protocol": 3,
    })
    poll = api_client.post("/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-2"})
    assert register.status_code == poll.status_code == 403
    assert register.json() == poll.json() == mismatch

    job_id, _, asset_id = _job(db_engine, "worker-2", status="running")
    requests = [
        (f"/api/v1/worker/jobs/{job_id}/start", {"worker_id": "worker-2"}),
        (f"/api/v1/worker/jobs/{job_id}/progress", {"worker_id": "worker-2", "progress": 1}),
        (f"/api/v1/worker/jobs/{job_id}/assets/{asset_id}/result", {
            "worker_id": "worker-2", "outcome": "result", "output": "done",
        }),
        (f"/api/v1/worker/jobs/{job_id}/result", {
            "worker_id": "worker-2", "outcome": "result", "output": "done",
        }),
    ]
    for route, payload in requests:
        response = api_client.post(route, headers=headers, json=payload)
        assert response.status_code == 403
        assert response.json() == mismatch


def test_requires_token(api_client):
    without_token = api_client.post("/api/v1/worker/register", json={})
    wrong_token = api_client.post("/api/v1/worker/register", headers={"Authorization": "Bearer wrong"}, json={})
    assert without_token.status_code == wrong_token.status_code == 401
    assert without_token.json() == wrong_token.json() == {"detail": "Worker-Token ungültig"}


def test_load_or_create_token(tmp_path):
    from marathon.server.worker_auth import load_or_create_token

    path = tmp_path / "nested" / "worker.token"
    first = load_or_create_token(path)
    assert len(first) >= 32
    assert path.is_file()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_or_create_token(path) == first


def test_register_new_worker(api_client, db_engine):
    _worker(db_engine, "new", status="stopped", name="Enrolled", skills=[])
    response = api_client.post("/api/v1/worker/register", headers=_headers("new"), json={
        "worker_id": "new", "name": "GPU", "client_version": "3.1",
        "capabilities": ["move_file", "copy_file"], "protocol": 3,
    })
    assert response.status_code == 200
    assert response.json() == {
        "worker_id": "new", "status": "stopped", "approved": True, "protocol": 3,
        "poll_timeout_s": 1.0,
        "availability": {"config": _default_availability(), "revision": 0},
    }
    worker = _row(db_engine, "workers", "id", "new")
    assert worker["status"] == "stopped"
    assert worker["skills"] == []
    assert worker["capabilities"] == ["move_file", "copy_file"]
    assert worker["online"] is True

    server_worker = api_client.post("/api/v1/worker/register", headers=server_headers, json={
        "worker_id": "server-worker", "name": "Server", "client_version": "3.1",
        "capabilities": [], "protocol": 3,
    })
    assert server_worker.status_code == 200
    assert server_worker.json()["status"] == "ready"
    assert _row(db_engine, "workers", "id", "server-worker")["skills"] == []


def test_register_rejects_protocol(api_client, db_engine):
    _worker(db_engine)
    response = api_client.post("/api/v1/worker/register", headers=headers, json={
        "worker_id": "worker-1", "name": "GPU", "client_version": "2.1", "capabilities": [],
        "protocol": 2,
    })
    assert response.status_code == 409
    assert response.json() == {"detail": "Protokollversion nicht unterstützt"}


def test_register_known_worker_resets_jobs(api_client, db_engine):
    original_skills = ["move_file", "copy_file"]
    _worker(db_engine, "worker-1", status="stopped", name="Original", skills=original_skills,
            last_seen=now - timedelta(days=1))
    assigned, _, _ = _job(db_engine, "worker-1", status="assigned")
    running, _, _ = _job(db_engine, "worker-1", status="running")
    response = api_client.post("/api/v1/worker/register", headers=headers, json={
        "worker_id": "worker-1", "name": "Changed", "client_version": "2.2", "capabilities": ["move_file"],
        "protocol": 3,
    })
    assert response.status_code == 200
    assert response.json()["status"] == "stopped"
    worker = _row(db_engine, "workers", "id", "worker-1")
    assert worker["name"] == "Original"
    assert worker["skills"] == original_skills
    assert worker["status"] == "stopped"
    assert worker["online"] is True
    assert worker["capabilities"] == ["move_file"]
    assert worker["client_version"] == "2.2"
    assert worker["ip_address"] == "testclient"
    assert worker["last_seen"] > now
    assert _row(db_engine, "jobs", "id", assigned)["status"] == "cancelled"
    interrupted = _row(db_engine, "jobs", "id", running)
    assert interrupted["status"] == "interrupted"
    assert interrupted["error"] == "Worker neu gestartet"



def _register_payload(worker_id: str, platform: str | None = None) -> dict:
    payload = {
        "worker_id": worker_id, "name": "Worker", "client_version": "3.1",
        "capabilities": [], "protocol": 3,
    }
    if platform is not None:
        payload["platform"] = platform
    return payload


def test_register_stores_platform(api_client, db_engine):
    response = api_client.post(
        "/api/v1/worker/register", headers=server_headers,
        json=_register_payload("server-worker", "Linux"),
    )
    assert response.status_code == 200
    assert _row(db_engine, "workers", "id", "server-worker")["platform"] == "Linux"


def test_register_platform_change_clears_reachability(api_client, db_engine):
    worker_id = "worker-platform-change"
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET platform = 'Linux' WHERE id = :worker_id"), {
            "worker_id": worker_id,
        })
        connection.execute(
            text(
                "INSERT INTO worker_share_reachability "
                "(worker_id, share_key, reachable, checked_at, expires_at) "
                "VALUES (:worker_id, 'media', true, :checked_at, :expires_at)"
            ), {"worker_id": worker_id, "checked_at": now, "expires_at": now + timedelta(hours=1)},
        )
        connection.execute(
            text(
                "INSERT INTO worker_fs_requests "
                "(id, worker_id, path, include_files, expires_at, purpose, share_key) "
                "VALUES ('listing-request', :worker_id, '/mnt/listing', false, :expires_at, 'listing', NULL), "
                "('share-check-request', :worker_id, '/mnt/share', false, :expires_at, 'share_check', 'media')"
            ), {"worker_id": worker_id, "expires_at": now + timedelta(minutes=1)},
        )

    def register(platform: str):
        return api_client.post(
            "/api/v1/worker/register", headers=_headers(worker_id),
            json=_register_payload(worker_id, platform),
        )

    assert register("Linux").status_code == 200
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM worker_share_reachability WHERE worker_id = :worker_id"),
            {"worker_id": worker_id},
        ).scalar_one() == 1
        assert connection.execute(
            text("SELECT purpose FROM worker_fs_requests WHERE worker_id = :worker_id ORDER BY purpose"),
            {"worker_id": worker_id},
        ).scalars().all() == ["listing", "share_check"]

    assert register("Windows").status_code == 200
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM worker_share_reachability WHERE worker_id = :worker_id"),
            {"worker_id": worker_id},
        ).scalar_one() == 0
        assert connection.execute(
            text("SELECT purpose FROM worker_fs_requests WHERE worker_id = :worker_id ORDER BY purpose"),
            {"worker_id": worker_id},
        ).scalars().all() == ["listing"]
    assert _row(db_engine, "workers", "id", worker_id)["platform"] == "Windows"


def test_register_without_platform_stores_empty(api_client, db_engine):
    worker_id = "worker-legacy-platform"
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET platform = 'Linux' WHERE id = :worker_id"), {
            "worker_id": worker_id,
        })
    response = api_client.post(
        "/api/v1/worker/register", headers=_headers(worker_id),
        json=_register_payload(worker_id),
    )
    assert response.status_code == 200
    assert _row(db_engine, "workers", "id", worker_id)["platform"] == ""


def test_register_rejects_platform_over_32_chars(api_client, db_engine):
    worker_id = "worker-long-platform"
    _worker(db_engine, worker_id)
    response = api_client.post(
        "/api/v1/worker/register", headers=_headers(worker_id),
        json=_register_payload(worker_id, "x" * 33),
    )
    assert response.status_code == 422
