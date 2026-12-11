"""HTTP end-to-end coverage for local watchfolder worker handoff."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from threading import Thread
from time import monotonic, sleep
import json

import pytest
from sqlalchemy import text

from api_worker_helpers import _headers, _worker, api_client
from auth_helpers import create_test_user, edit_lock_headers, sign_in
from marathon.common.worker_paths import share_key, share_root
from marathon.server.config import EngineConfig
from marathon.server.engine.tick import run_engine_tick


# CONFIG
app_name = "Marathon local watchfolder E2E tests"
app_version = "1.0.0"
worker_a = "worker-a"
worker_b = "worker-b"
watch_path = r"D:\Watch"
copy_target = r"\\srv\share\out"
copy_path = copy_target + r"\clip.mov"
scan_wait_s = 5


# FUNC
def _module(module_id: str, type_id: str, name: str, settings: dict) -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": name,
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": settings,
        "locked": False,
    }


def _poll_worker(client, worker_id: str) -> dict:
    response = client.post(
        "/api/v1/worker/poll",
        headers=_headers(worker_id),
        json={"worker_id": worker_id, "running": [], "available": True, "availability_revision": 0},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _send_scan_result(client, worker_id: str, request_id: str, files: list[dict]) -> None:
    response = client.post(
        f"/api/v1/worker/scan-requests/{request_id}/pages",
        headers=_headers(worker_id),
        json={"seq": 0, "files": files, "done": True},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}


def _module_map(graph: dict) -> dict[str, dict]:
    return {module["id"]: module for module in graph["modules"]}


# TESTS
def test_watchfolder_copy_and_local_worker_rebind_over_http(api_client, db_engine, monkeypatch):
    from marathon.server.api import local_fs, worker as worker_api

    client = api_client
    with db_engine.begin() as connection:
        admin = create_test_user(connection, "watch-e2e-admin@test.local", "admin")
    sign_in(client.app, admin)
    engine_config = EngineConfig(poll_timeout_s=0.1, worker_timeout_s=3600)
    client.app.state.engine_config = engine_config
    monkeypatch.setattr(local_fs, "fs_request_timeout_s", 2)

    for worker_id, name, skills in (
        (worker_a, "Rechner A", ["watchfolder", "copy_file"]),
        (worker_b, "Rechner B", ["copy_file", "watchfolder"]),
    ):
        _worker(db_engine, worker_id, name=name, skills=skills)
        with db_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE workers SET online = true, client_available = true, platform = 'Windows', last_seen = :now, "
                    "capabilities = CAST(:skills AS jsonb), skills = CAST(:skills AS jsonb) "
                    "WHERE id = :worker_id"
                ),
                {"now": datetime.now(timezone.utc), "skills": json.dumps(skills), "worker_id": worker_id},
            )

    target_share = share_root(copy_target)
    assert target_share is not None
    checked_at = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO worker_share_reachability "
                "(worker_id, share_key, reachable, checked_at, expires_at) "
                "VALUES (:worker_id, :share_key, true, :checked_at, :expires_at)"
            ),
            {
                "worker_id": worker_a,
                "share_key": share_key(target_share),
                "checked_at": checked_at,
                "expires_at": checked_at + timedelta(minutes=5),
            },
        )

    created = client.post("/api/v1/workflows", json={"name": "Lokaler Watchfolder E2E"})
    assert created.status_code == 201, created.text
    workflow_id = created.json()["id"]
    graph_url = f"/api/v1/workflows/{workflow_id}/graph"
    headers = edit_lock_headers(client, "workflow", workflow_id)
    saved = client.put(
        graph_url,
        headers=headers,
        json={
            "base_version": created.json()["version"],
            "modules": [
                _module(
                    "watch",
                    "watchfolder",
                    "Watchfolder",
                    {
                        "path": {"location": "local", "worker_id": worker_a, "path": watch_path},
                        "include": "",
                        "exclude": "",
                        "wait_s": scan_wait_s,
                        "recursive": False,
                    },
                ),
                _module(
                    "copy",
                    "copy_file",
                    "Datei kopieren",
                    {
                        "target": {"location": "network", "worker_id": None, "path": copy_target},
                        "checksum": "Keine",
                        "numbered": False,
                        "parallel": 1,
                    },
                ),
            ],
            "connections": [
                {"source_module_id": "watch", "source_output_id": "success", "target_module_id": "copy"}
            ],
        },
    )
    assert saved.status_code == 200, saved.text

    started = client.put(f"/api/v1/workflows/{workflow_id}/active", json={"active": True})
    assert started.status_code == 200, started.text
    tick_at = datetime.now(timezone.utc)
    first_tick = run_engine_tick(db_engine, tick_at, engine_config)
    assert first_tick["watch_scans"] == 1
    simulated_now = [tick_at]
    monkeypatch.setattr(worker_api, "_utc_now", lambda: simulated_now[0])

    first_poll = _poll_worker(client, worker_a)
    assert len(first_poll.get("scan", [])) == 1
    first_scan = first_poll["scan"][0]
    assert first_scan["path"] == watch_path
    files = [{"path": watch_path + r"\clip.mov", "size": 16, "mtime_ns": 1_700_000_000_000_000_000}]
    simulated_now[0] = tick_at
    _send_scan_result(client, worker_a, first_scan["id"], files)

    second_tick_at = tick_at + timedelta(seconds=scan_wait_s)
    second_tick = run_engine_tick(db_engine, second_tick_at, engine_config)
    assert second_tick["watch_scans"] == 1
    simulated_now[0] = second_tick_at
    second_poll = _poll_worker(client, worker_a)
    assert len(second_poll.get("scan", [])) == 1
    _send_scan_result(client, worker_a, second_poll["scan"][0]["id"], files)

    third_tick_at = tick_at + timedelta(seconds=2 * scan_wait_s)
    third_tick = run_engine_tick(db_engine, third_tick_at, engine_config)
    assert third_tick["watch_scans"] == 1
    simulated_now[0] = third_tick_at
    graph_response = client.get(graph_url)
    assert graph_response.status_code == 200, graph_response.text
    watch_module = _module_map(graph_response.json())["watch"]
    assert watch_module["counters"]["new"] == 1
    with db_engine.connect() as connection:
        last_new_count = connection.execute(
            text("SELECT last_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch'"),
            {"id": workflow_id},
        ).scalar_one()
        asset = connection.execute(
            text(
                "SELECT id, locality_worker_id FROM assets "
                "WHERE workflow_id = :id AND metadata ->> 'source_path' = :path"
            ),
            {"id": workflow_id, "path": files[0]["path"]},
        ).mappings().one()
    assert last_new_count == 1
    assert asset["locality_worker_id"] == worker_a

    owner_poll = _poll_worker(client, worker_a)
    other_poll = _poll_worker(client, worker_b)
    assert len(owner_poll.get("jobs", [])) == 1
    assert len(owner_poll.get("scan", [])) == 1
    _send_scan_result(client, worker_a, owner_poll["scan"][0]["id"], files)
    assert not other_poll.get("jobs")
    job = owner_poll["jobs"][0]
    assert job["type_id"] == "copy_file"
    assert job["settings"]["target"]["path"] == copy_target
    assert client.post(
        f"/api/v1/worker/jobs/{job['job_id']}/start",
        headers=_headers(worker_a),
        json={"worker_id": worker_a},
    ).status_code == 200
    job_result = client.post(
        f"/api/v1/worker/jobs/{job['job_id']}/result",
        headers=_headers(worker_a),
        json={
            "worker_id": worker_a,
            "outcome": "result",
            "output": "original",
            "spawned": [{"path": copy_path, "output": "success", "log": []}],
        },
    )
    assert job_result.status_code == 200, job_result.text
    assert job_result.json()["accepted"] is True
    with db_engine.connect() as connection:
        copied_asset = connection.execute(
            text(
                "SELECT locality_worker_id FROM assets "
                "WHERE workflow_id = :id AND metadata ->> 'path' = :path"
            ),
            {"id": workflow_id, "path": copy_path},
        ).mappings().one()
    assert copied_asset["locality_worker_id"] is None

    presence_response = client.post("/api/v1/worker/presence-token", headers=_headers(worker_b))
    assert presence_response.status_code == 200, presence_response.text
    presence_headers = {"X-Marathon-Worker-Presence": presence_response.json()["presence_token"]}
    active_bind = client.post(
        f"/api/v1/workflows/{workflow_id}/bind-local-worker",
        headers=presence_headers,
        json={"worker_id": worker_b},
    )
    assert active_bind.status_code == 409

    stopped = client.post(f"/api/v1/workflows/{workflow_id}/stop")
    assert stopped.status_code == 200, stopped.text
    previous_version = client.get(graph_url).json()["version"]
    bind_result = {}

    def bind_to_worker_b() -> None:
        bind_result["response"] = client.post(
            f"/api/v1/workflows/{workflow_id}/bind-local-worker",
            headers=presence_headers,
            json={"worker_id": worker_b},
        )

    bind_thread = Thread(target=bind_to_worker_b, name="local-watchfolder-bind", daemon=True)
    bind_thread.start()
    bind_deadline = monotonic() + 3
    fs_request = None
    while monotonic() < bind_deadline and bind_thread.is_alive():
        worker_poll = _poll_worker(client, worker_b)
        requests = worker_poll.get("fs", [])
        if requests:
            fs_request = requests[0]
            break
        sleep(0.01)
    assert fs_request is not None, "Rechner B erhielt keine Ordner-Anfrage"
    assert fs_request["path"] == watch_path
    fs_result = client.post(
        f"/api/v1/worker/fs-requests/{fs_request['id']}/result",
        headers=_headers(worker_b),
        json={"error": "not_found"},
    )
    assert fs_result.status_code == 200, fs_result.text
    bind_thread.join(timeout=5)
    assert not bind_thread.is_alive(), "Pfadtest wurde nicht abgeschlossen"
    rebound = bind_result["response"]
    assert rebound.status_code == 200, rebound.text
    assert rebound.json()["graph"]["version"] > previous_version
    assert rebound.json()["checks"] == [{
        "module_id": "watch",
        "key": "path",
        "path": watch_path,
        "status": "missing",
        "message": f"Ordner nicht gefunden: {watch_path}",
    }]

    cleanup_tick = run_engine_tick(
        db_engine, tick_at + timedelta(seconds=3 * scan_wait_s), engine_config
    )
    assert cleanup_tick["watch_scans"] == 0
    restarted = client.put(f"/api/v1/workflows/{workflow_id}/active", json={"active": True})
    assert restarted.status_code == 200, restarted.text
    rebound_tick = run_engine_tick(
        db_engine, tick_at + timedelta(seconds=4 * scan_wait_s), engine_config
    )
    assert rebound_tick["watch_scans"] == 1
    assert not _poll_worker(client, worker_a).get("scan")
    rebound_poll = _poll_worker(client, worker_b)
    assert len(rebound_poll.get("scan", [])) == 1
    assert rebound_poll["scan"][0]["path"] == watch_path
