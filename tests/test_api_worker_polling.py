"""Worker polling and shutdown API tests."""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from threading import Event, Thread
from time import monotonic, sleep

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.common.availability import default_availability
from marathon.common.share_mount import local_share_path
from marathon.server import config as server_config
from marathon.server.config import EngineConfig
from marathon.server.proxy import proxy_settings
from marathon.server.db.share_checks import request_share_check
from marathon.server.db.worker_fs_requests import create_fs_request
from marathon.server.db.worker_scan_requests import create_scan_request
from api_worker_helpers import api_client, _batch_job, _headers, _job, _row, _worker, _workflow, headers, now


def test_poll_sends_changed_availability_and_status(api_client, db_engine):
    _worker(db_engine, "worker-1", status="draining", approved=False)
    stored = {"idle": {"enabled": True, "minutes": 20}, "blocked_processes": ["Editor.EXE"]}
    statement = text(
        "UPDATE workers SET availability_config = :config, availability_revision = 7 WHERE id = 'worker-1'"
    ).bindparams(bindparam("config", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(statement, {"config": stored})

    started = monotonic()
    response = api_client.post("/api/v1/worker/poll", headers=headers, json={
        "worker_id": "worker-1", "availability_revision": 6,
    })
    assert monotonic() - started < 0.8
    assert response.status_code == 200
    assert response.json() == {
        "jobs": [], "cancel": [], "status": "draining", "approved": False,
        "availability": {
            "config": {
                **default_availability(),
                "idle": {
                    "enabled": True, "minutes": 20, "max_cpu_percent": 25,
                    "max_ram_percent": 75, "max_gpu_percent": 20,
                },
                "blocked_processes": ["Editor.EXE"],
            },
            "revision": 7,
        },
    }


def test_poll_current_availability_revision_waits_without_update(api_client, db_engine):
    _worker(db_engine)
    started = monotonic()
    response = api_client.post("/api/v1/worker/poll", headers=headers, json={
        "worker_id": "worker-1", "availability_revision": 0,
    })
    assert response.status_code == 200
    assert "availability" not in response.json()
    assert response.json()["status"] == "ready"
    assert response.json()["approved"] is True
    assert monotonic() - started >= 0.9


def test_unavailable_poll_drops_assigned_jobs_without_attempt(api_client, db_engine):
    _worker(db_engine)
    job_id, _, _ = _job(db_engine)
    reason = "temporary maintenance " * 15
    response = api_client.post("/api/v1/worker/poll", headers=headers, json={
        "worker_id": "worker-1", "available": False, "availability_reason": reason,
        "availability_revision": 0,
    })
    assert response.status_code == 200
    worker = _row(db_engine, "workers", "id", "worker-1")
    assert worker["client_available"] is False
    assert worker["availability_reason"] == reason[:200]
    job = _row(db_engine, "jobs", "id", job_id)
    assert job["status"] == "cancelled"
    assert job["attempt"] == 1
    assert _row(db_engine, "assets", "id", _row(db_engine, "job_assets", "job_id", job_id)["asset_id"])["attempts"] == 0


def test_poll_returns_assigned_jobs(api_client, db_engine):
    job_id, _, asset_ids = _batch_job(db_engine, status="assigned")
    response = api_client.post("/api/v1/worker/poll", headers=headers,
                               json={"worker_id": "worker-1", "availability_revision": 0})
    assert response.status_code == 200
    jobs = response.json()["jobs"]
    assert len(jobs) == 1
    assert jobs[0] == {
        "job_id": job_id, "type_id": "copy", "settings": {"_profiles": {}},
        "assets": [
            {
                "id": asset_id,
                "name": f"{asset_id}.mov",
                "path": f"/media/{asset_id}.mov",
                "metadata": {"path": f"/media/{asset_id}.mov"},
            }
            for asset_id in sorted(asset_ids)
        ],
    }
    assert _row(db_engine, "workers", "id", "worker-1")["online"] is True
    assert response.json()["cancel"] == []
    assert response.json()["status"] == "ready"
    assert response.json()["approved"] is True



def test_poll_translates_job_paths_for_linux_worker(api_client, db_engine):
    from sqlalchemy import bindparam

    job_id, _, asset_id = _job(db_engine, status="assigned")
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET platform = 'Linux' WHERE id = 'worker-1'")
        )
        connection.execute(
            text(
                "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
                "VALUES ('worker-1', :share, :share_key, '/mnt/media', 0)"
            ),
            {"share": r"\\srv\media", "share_key": r"\\srv\media".casefold()},
        )
        connection.execute(
            text("UPDATE jobs SET settings = :settings WHERE id = :job_id").bindparams(
                bindparam("settings", type_=JSONB)
            ),
            {"settings": {"target": r"\\srv\media\out"}, "job_id": job_id},
        )
        connection.execute(
            text("UPDATE assets SET metadata = :metadata WHERE id = :asset_id").bindparams(
                bindparam("metadata", type_=JSONB)
            ),
            {
                "metadata": {"path": r"\\srv\media\in\input.mxf", "source_path": r"\\srv\media\source.mxf"},
                "asset_id": asset_id,
            },
        )

    response = api_client.post(
        "/api/v1/worker/poll", headers=headers,
        json={"worker_id": "worker-1", "availability_revision": 0},
    )

    assert response.status_code == 200
    job = response.json()["jobs"][0]
    assert job["settings"]["target"] == "/mnt/media/out"
    assert job["assets"][0]["path"] == "/mnt/media/in/input.mxf"
    assert job["assets"][0]["metadata"]["source_path"] == "/mnt/media/source.mxf"

def test_poll_returns_when_status_changes_from_known_value(api_client, db_engine, monkeypatch):
    import marathon.server.api.worker as worker_api

    _worker(db_engine)
    api_client.app.state.engine_config = EngineConfig(poll_timeout_s=3)
    poll_checked = Event()
    release_poll = Event()
    responses = []
    original_poll = worker_api._poll

    def checked_poll(*args):
        response = original_poll(*args)
        poll_checked.set()
        release_poll.wait(timeout=2)
        return response

    monkeypatch.setattr(worker_api, '_poll', checked_poll)
    poll_thread = Thread(target=lambda: responses.append(api_client.post(
        '/api/v1/worker/poll', headers=headers, json={
            'worker_id': 'worker-1', 'availability_revision': 0, 'known_status': 'ready',
        }
    )), daemon=True)
    poll_thread.start()
    try:
        assert poll_checked.wait(1)
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE workers SET status = 'stopped' WHERE id = 'worker-1'"))
        changed_at = monotonic()
        release_poll.set()
        poll_thread.join(timeout=2)
        assert not poll_thread.is_alive()
        assert len(responses) == 1
        assert responses[0].status_code == 200
        assert responses[0].json()['status'] == 'stopped'
        assert monotonic() - changed_at <= 2
    finally:
        release_poll.set()
        poll_thread.join(timeout=4)


def test_poll_returns_when_approval_changes_from_known_value(api_client, db_engine, monkeypatch):
    import marathon.server.api.worker as worker_api

    _worker(db_engine, approved=False)
    api_client.app.state.engine_config = EngineConfig(poll_timeout_s=3)
    poll_checked = Event()
    release_poll = Event()
    responses = []
    original_poll = worker_api._poll

    def checked_poll(*args):
        response = original_poll(*args)
        poll_checked.set()
        release_poll.wait(timeout=2)
        return response

    monkeypatch.setattr(worker_api, '_poll', checked_poll)
    poll_thread = Thread(target=lambda: responses.append(api_client.post(
        '/api/v1/worker/poll', headers=headers, json={
            'worker_id': 'worker-1', 'availability_revision': 0, 'known_approved': False,
        }
    )), daemon=True)
    poll_thread.start()
    try:
        assert poll_checked.wait(1)
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE workers SET approved = TRUE WHERE id = 'worker-1'"))
        changed_at = monotonic()
        release_poll.set()
        poll_thread.join(timeout=2)
        assert not poll_thread.is_alive()
        assert len(responses) == 1
        assert responses[0].status_code == 200
        assert responses[0].json()['approved'] is True
        assert monotonic() - changed_at <= 2
    finally:
        release_poll.set()
        poll_thread.join(timeout=4)


def test_poll_returns_when_known_status_already_differs(api_client, db_engine):
    _worker(db_engine)
    api_client.app.state.engine_config = EngineConfig(poll_timeout_s=3)
    started = monotonic()
    response = api_client.post('/api/v1/worker/poll', headers=headers, json={
        'worker_id': 'worker-1', 'availability_revision': 0, 'known_status': 'stopped',
    })

    assert response.status_code == 200
    assert response.json()['status'] == 'ready'
    assert monotonic() - started <= 2


def test_poll_waits_when_known_state_matches_current_state(api_client, db_engine):
    _worker(db_engine)
    api_client.app.state.engine_config = EngineConfig(poll_timeout_s=1.1)
    started = monotonic()
    response = api_client.post('/api/v1/worker/poll', headers=headers, json={
        'worker_id': 'worker-1', 'availability_revision': 0,
        'known_status': 'ready', 'known_approved': True,
    })

    assert response.status_code == 200
    assert response.json()['status'] == 'ready'
    assert response.json()['approved'] is True
    assert 0.9 <= monotonic() - started <= 2


def test_poll_without_known_state_waits_as_before(api_client, db_engine):
    _worker(db_engine)
    api_client.app.state.engine_config = EngineConfig(poll_timeout_s=1.1)
    started = monotonic()
    response = api_client.post('/api/v1/worker/poll', headers=headers, json={
        'worker_id': 'worker-1', 'availability_revision': 0,
    })

    assert response.status_code == 200
    assert response.json()['status'] == 'ready'
    assert response.json()['approved'] is True
    assert 0.9 <= monotonic() - started <= 2


def test_poll_times_out_empty(api_client, db_engine):
    _worker(db_engine)
    started = monotonic()
    response = api_client.post("/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-1", "availability_revision": 0})
    duration = monotonic() - started
    assert response.status_code == 200
    assert response.json() == {"jobs": [], "cancel": [], "status": "ready", "approved": True}
    assert "availability" not in response.json()
    assert 0.9 <= duration <= 3


def test_poll_returns_early_when_job_appears(api_client, db_engine):
    _worker(db_engine)
    results = []
    started = monotonic()
    poll_thread = Thread(target=lambda: results.append(api_client.post(
        "/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-1", "availability_revision": 0}
    )))
    poll_thread.start()
    sleep(0.3)
    job_id, _, _ = _job(db_engine, "worker-1")
    poll_thread.join(timeout=1.5)
    assert not poll_thread.is_alive()
    assert monotonic() - started < 1
    assert results[0].status_code == 200
    assert results[0].json()["jobs"][0]["job_id"] == job_id


def test_poll_cancel_lists(api_client, db_engine):
    _worker(db_engine)
    cancelling, _, _ = _job(db_engine, status="cancelling")
    running, _, _ = _job(db_engine, status="running")
    response = api_client.post("/api/v1/worker/poll", headers=headers, json={
        "worker_id": "worker-1", "running": [cancelling, running, "unknown-job"], "availability_revision": 0,
    })
    assert response.status_code == 200
    assert response.json() == {"jobs": [], "cancel": [cancelling, "unknown-job"], "status": "ready", "approved": True}


def test_poll_deleted_worker_token_is_unauthorized(api_client, db_engine):
    _worker(db_engine, "deleted-worker")
    with db_engine.begin() as connection:
        connection.execute(text("DELETE FROM workers WHERE id = 'deleted-worker'"))
    response = api_client.post("/api/v1/worker/poll", headers=_headers("deleted-worker"), json={
        "worker_id": "deleted-worker", "availability_revision": 0,
    })
    assert response.status_code == 401
    assert response.json() == {"detail": "Worker-Token ungültig"}


def test_poll_touches_worker(api_client, db_engine):
    _worker(db_engine, "stopped-worker", status="stopped", last_seen=now - timedelta(days=1))
    _job(db_engine, "stopped-worker")
    response = api_client.post("/api/v1/worker/poll", headers=_headers("stopped-worker"), json={"worker_id": "stopped-worker", "availability_revision": 0})
    assert response.status_code == 200
    stopped = _row(db_engine, "workers", "id", "stopped-worker")
    assert stopped["status"] == "stopped"
    assert stopped["online"] is True
    assert stopped["last_seen"] > now

    _worker(db_engine, "locked-worker", status="stopped", last_seen=now - timedelta(days=1))
    _job(db_engine, "locked-worker")
    locked_response = api_client.post("/api/v1/worker/poll", headers=_headers("locked-worker"),
                                      json={"worker_id": "locked-worker", "availability_revision": 0})
    assert locked_response.status_code == 200
    inactive = _row(db_engine, "workers", "id", "locked-worker")
    assert inactive["status"] == "stopped"
    assert inactive["online"] is True
    assert inactive["last_seen"] > now


def test_poll_returns_when_shutdown_requested(api_client, db_engine):
    _worker(db_engine)
    app = api_client.app
    app.state.engine_config = EngineConfig(poll_timeout_s=25)
    if not hasattr(app.state, "shutdown_event"):
        app.state.shutdown_event = Event()
    responses = []
    poll_thread = Thread(target=lambda: responses.append(api_client.post(
        "/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-1", "availability_revision": 0}
    )), daemon=True)
    poll_thread.start()
    sleep(0.3)
    shutdown_at = monotonic()
    app.state.shutdown_event.set()
    poll_thread.join(timeout=1.45)
    elapsed = monotonic() - shutdown_at

    assert not poll_thread.is_alive()
    assert len(responses) == 1
    assert responses[0].status_code == 200
    assert responses[0].json() == {"jobs": [], "cancel": []}
    assert elapsed < 1.5


def test_poll_bounded_when_worker_row_locked(api_client, db_engine):
    _worker(db_engine)
    lock_connection = db_engine.connect()
    lock_transaction = lock_connection.begin()
    lock_connection.execute(text("SELECT id FROM workers WHERE id = 'worker-1' FOR UPDATE"))
    responses = []
    started = monotonic()
    poll_thread = Thread(target=lambda: responses.append(api_client.post(
        "/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-1", "availability_revision": 0}
    )))

    def waiting_updates():
        with db_engine.connect() as connection:
            return connection.execute(text(
                "SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND wait_event_type = 'Lock' AND query LIKE 'UPDATE workers SET last_seen%'"
            )).scalar_one()

    try:
        poll_thread.start()
        deadline = started + api_client.app.state.engine_config.poll_timeout_s + 3.0
        while monotonic() < deadline and not waiting_updates() and poll_thread.is_alive():
            sleep(0.05)
        assert waiting_updates() > 0
        poll_thread.join(timeout=max(0, deadline - monotonic()))
        assert not poll_thread.is_alive()
        assert monotonic() - started <= api_client.app.state.engine_config.poll_timeout_s + 3.0
        assert responses[0].status_code in (200, 503)
        while monotonic() < deadline and waiting_updates():
            sleep(0.05)
        assert waiting_updates() == 0
    finally:
        lock_transaction.rollback()
        lock_connection.close()
        poll_thread.join(timeout=2)


def test_poll_returns_with_shutdown_during_threadpool_query(api_client, db_engine, monkeypatch):
    import marathon.server.api.worker as worker_api

    _worker(db_engine)
    started = Event()
    release = Event()
    responses = []

    async def blocked_query(function, *args):
        started.set()
        while not release.is_set():
            await asyncio.sleep(0.01)
        return True

    monkeypatch.setattr(worker_api, "run_in_threadpool", blocked_query)
    poll_thread = Thread(target=lambda: responses.append(api_client.post(
        "/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-1", "availability_revision": 0}
    )), daemon=True)
    poll_thread.start()
    assert started.wait(1)
    shutdown_at = monotonic()
    api_client.app.state.shutdown_event.set()
    poll_thread.join(timeout=0.5)
    returned_within_half_second = not poll_thread.is_alive()
    release.set()
    poll_thread.join(timeout=2)

    assert returned_within_half_second
    assert not poll_thread.is_alive()
    assert len(responses) == 1
    assert responses[0].status_code == 200
    assert responses[0].json() == {"jobs": [], "cancel": []}
    assert monotonic() - shutdown_at <= 0.5


def test_threadpool_poll_cancellation_propagates(monkeypatch):
    import marathon.server.api.worker as worker_api

    async def exercise():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = asyncio.Event()
        unhandled = []
        previous_handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda _loop, context: unhandled.append(context))

        async def failing_query(function, *args):
            started.set()
            await release.wait()
            raise RuntimeError("query failed after poll cancellation")

        async def keep_waiting():
            return False

        monkeypatch.setattr(worker_api, "run_in_threadpool", failing_query)
        poll = asyncio.create_task(worker_api._run_threadpool_until(loop.time() + 5, keep_waiting, lambda: None))
        await started.wait()
        poll.cancel()
        with pytest.raises(asyncio.CancelledError):
            await poll
        release.set()
        await asyncio.sleep(0.02)
        loop.set_exception_handler(previous_handler)
        assert unhandled == []

    asyncio.run(exercise())


def _set_worker_client_version(db_engine, worker_id, version):
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET client_version = :version WHERE id = :worker_id"),
            {"worker_id": worker_id, "version": version},
        )


def _client_package(monkeypatch, tmp_path, *, version="2.0.1", server_url="https://public.example"):
    package_dir = tmp_path / "client-package"
    package_dir.mkdir()
    (package_dir / "MarathonWorker.exe").write_bytes(b"client package")
    info = {"version": version, "sha256": "a" * 64, "server_url": server_url}
    (package_dir / "client.json").write_text(json.dumps(info), encoding="utf-8")
    monkeypatch.setattr(server_config, "client_package_dir", package_dir)
    return info


def test_poll_offers_new_client_version(api_client, db_engine, monkeypatch, tmp_path):
    _worker(db_engine)
    _set_worker_client_version(db_engine, "worker-1", "2.0.0")
    info = _client_package(monkeypatch, tmp_path)

    response = api_client.post(
        "/api/v1/worker/poll", headers=headers,
        json={"worker_id": "worker-1", "availability_revision": 0},
    )

    assert response.status_code == 200
    assert response.json()["client_update"] == {
        "version": info["version"],
        "url": "/api/v1/client/package",
        "sha256": info["sha256"],
    }


def test_poll_does_not_offer_matching_client_version(api_client, db_engine, monkeypatch, tmp_path):
    _worker(db_engine)
    info = _client_package(monkeypatch, tmp_path)
    _set_worker_client_version(db_engine, "worker-1", info["version"])

    response = api_client.post(
        "/api/v1/worker/poll", headers=headers,
        json={"worker_id": "worker-1", "availability_revision": 0},
    )

    assert response.status_code == 200
    assert "client_update" not in response.json()


def test_poll_does_not_offer_client_update_to_server_worker(api_client, db_engine, monkeypatch, tmp_path):
    _worker(db_engine, "server-worker")
    _set_worker_client_version(db_engine, "server-worker", "2.0.0")
    _client_package(monkeypatch, tmp_path)

    response = api_client.post(
        "/api/v1/worker/poll", headers=_headers("server-worker"),
        json={"worker_id": "server-worker", "availability_revision": 0},
    )

    assert response.status_code == 200
    assert "client_update" not in response.json()


def test_poll_does_not_offer_client_update_without_package(api_client, db_engine, monkeypatch, tmp_path):
    _worker(db_engine)
    _set_worker_client_version(db_engine, "worker-1", "2.0.0")
    package_dir = tmp_path / "empty-client-package"
    package_dir.mkdir()
    monkeypatch.setattr(server_config, "client_package_dir", package_dir)

    response = api_client.post(
        "/api/v1/worker/poll", headers=headers,
        json={"worker_id": "worker-1", "availability_revision": 0},
    )

    assert response.status_code == 200
    assert "client_update" not in response.json()


def test_poll_offers_client_for_different_public_address(
    api_client, db_engine, monkeypatch, tmp_path
):
    _worker(db_engine)
    _set_worker_client_version(db_engine, "worker-1", "2.0.0")
    info = _client_package(monkeypatch, tmp_path, server_url="https://built.example")
    api_client.app.state.proxy_settings = proxy_settings("https://public.example", False, [])

    response = api_client.post(
        "https://public.example/api/v1/worker/poll", headers=headers,
        json={"worker_id": "worker-1", "availability_revision": 0},
    )

    assert response.status_code == 200
    assert response.json()["client_update"] == {
        "version": info["version"],
        "url": "/api/v1/client/package",
        "sha256": info["sha256"],
    }


def test_poll_returns_configured_scan_page_and_heartbeat_limits(api_client, db_engine):
    worker_id = "worker-1"
    _worker(db_engine, worker_id)
    workflow_id = _workflow(db_engine)
    created_at = datetime.now(timezone.utc)
    settings = {
        "path": {"location": "local", "worker_id": worker_id, "path": "/watch"},
        "include": "mxf", "exclude": "tmp", "wait_s": 5, "recursive": True,
    }
    with db_engine.begin() as connection:
        create_scan_request(
            connection, worker_id, workflow_id, "watch", "Watch", created_at, settings, created_at
        )
    api_client.app.state.engine_config = EngineConfig(
        poll_timeout_s=1, scan_page_files=7, scan_heartbeat_timeout_s=10
    )

    response = api_client.post(
        "/api/v1/worker/poll", headers=_headers(worker_id),
        json={"worker_id": worker_id, "availability_revision": 0},
    )

    assert response.status_code == 200
    assert response.json()["scan"][0]["page_files"] == 7
    assert response.json()["scan"][0]["heartbeat_s"] == 3



def test_poll_credentials_are_scoped_to_windows_jobs_and_requests(api_client, db_engine, caplog):
    worker_ids = ("worker-1", "server-worker", "worker-linux", "worker-empty")
    job_data = {}
    for worker_id in worker_ids:
        job_data[worker_id] = _job(db_engine, worker_id, status="assigned")

    scan_workflows = {worker_id: _workflow(db_engine) for worker_id in ("worker-1", "worker-linux")}
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET platform = :platform WHERE id = :worker_id"),
            [
                {"worker_id": "worker-1", "platform": "Windows"},
                {"worker_id": "server-worker", "platform": "Windows"},
                {"worker_id": "worker-linux", "platform": "Linux"},
                {"worker_id": "worker-empty", "platform": "Windows"},
            ],
        )
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES (:key, :value) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value").bindparams(
                bindparam("value", type_=JSONB)
            ),
            [
                {"key": "folder_dialog.servers", "value": [
                    {"name": "Media", "address": "srv"},
                    {"name": "Settings", "address": "settings-srv"},
                    {"name": "Asset", "address": "asset-srv"},
                    {"name": "Source", "address": "source-srv"},
                    {"name": "Other", "address": "other"},
                ]},
                {"key": "folder_dialog.credentials", "value": {
                    server: {"username": "DOMAIN\\alice", "password": "poll-secret"}
                    for server in ("srv", "settings-srv", "asset-srv", "source-srv")
                }},
            ],
        )
        for worker_id, (job_id, _, asset_id) in job_data.items():
            if worker_id == "worker-1":
                asset_path = r"\\other\share\asset.mxf"
                source_path = r"\\other\share\source.mxf"
                target_path = r"\\settings-srv\media\out"
            elif worker_id == "server-worker":
                asset_path = r"\\asset-srv\media\asset.mxf"
                source_path = r"\\source-srv\archive\source.mxf"
                target_path = r"\\other\share\out"
            elif worker_id == "worker-empty":
                asset_path = r"\\other\share\asset.mxf"
                source_path = r"\\other\share\source.mxf"
                target_path = r"\\other\share\out"
            else:
                asset_path = r"\\srv\media\asset.mxf"
                source_path = r"\\srv\archive\source.mxf"
                target_path = r"\\srv\media\out"
            connection.execute(
                text("UPDATE jobs SET settings = :settings WHERE id = :job_id").bindparams(
                    bindparam("settings", type_=JSONB)
                ),
                {"settings": {"target": target_path}, "job_id": job_id},
            )
            connection.execute(
                text("UPDATE assets SET metadata = :metadata WHERE id = :asset_id").bindparams(
                    bindparam("metadata", type_=JSONB)
                ),
                {"metadata": {
                    "path": asset_path,
                    "source_path": source_path,
                }, "asset_id": asset_id},
            )

        created_at = datetime.now(timezone.utc)
        for worker_id in ("worker-1", "worker-linux"):
            create_fs_request(connection, worker_id, r"\\srv\media\folder", True, created_at)
            check_path = r"\\srv\media" if worker_id == "worker-1" else "/mnt/media"
            request_share_check(connection, worker_id, r"\\srv\media", check_path, created_at)
            workflow_id = scan_workflows[worker_id]
            scan_settings = {
                "path": {"location": "network", "path": r"\\srv\media\watch"},
                "include": "mxf", "exclude": "tmp", "wait_s": 5, "recursive": True,
            }
            create_scan_request(
                connection, worker_id, workflow_id, "watch", "Watch", created_at,
                scan_settings, created_at,
            )
    expected_share = [{"server": "srv", "username": "DOMAIN\\alice", "password": "poll-secret"}]
    expected_job = [
        {"server": server, "username": "DOMAIN\\alice", "password": "poll-secret"}
        for server in ("settings-srv", "asset-srv", "source-srv")
    ]
    expected_server_job = expected_job[1:]
    with caplog.at_level(logging.DEBUG):
        windows = api_client.post(
            "/api/v1/worker/poll", headers=_headers("worker-1"),
            json={"worker_id": "worker-1", "availability_revision": 0},
        )
        server_worker = api_client.post(
            "/api/v1/worker/poll", headers=_headers("server-worker"),
            json={"worker_id": "server-worker", "availability_revision": 0},
        )
        linux = api_client.post(
            "/api/v1/worker/poll", headers=_headers("worker-linux"),
            json={"worker_id": "worker-linux", "availability_revision": 0},
        )
        no_credentials = api_client.post(
            "/api/v1/worker/poll", headers=_headers("worker-empty"),
            json={"worker_id": "worker-empty", "availability_revision": 0},
        )

    assert windows.status_code == server_worker.status_code == linux.status_code == no_credentials.status_code == 200
    assert windows.json()["jobs"][0]["credentials"] == expected_job[:1]
    assert all(item["credentials"] == expected_share for item in windows.json()["fs"])
    assert any(item["purpose"] == "share_check" for item in windows.json()["fs"])
    assert windows.json()["scan"][0]["credentials"] == expected_share
    assert server_worker.json()["jobs"][0]["credentials"] == expected_server_job
    assert "credentials" not in linux.json()["jobs"][0]
    assert all("credentials" not in item for item in linux.json()["fs"])
    assert all("credentials" not in item for item in linux.json()["scan"])
    assert "credentials" not in no_credentials.json()["jobs"][0]
    assert "poll-secret" not in caplog.text



@pytest.mark.parametrize(("job_path", "server", "share", "relative_path"), [
    (r"\\srv\media\in\a.mxf", "srv", "media", "in/a.mxf"),
    (r"\\SRV\Media\a.mxf", "SRV", "Media", "a.mxf"),
])
def test_poll_linux_server_worker_mount_credentials(api_client, db_engine, caplog, job_path, server, share, relative_path):
    worker_id = "server-worker"
    _, workflow_id, asset_id = _job(db_engine, worker_id, status="assigned")
    created_at = datetime.now(timezone.utc)
    mount_path = "/mnt/marathon/srv/media"
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET platform = 'Linux' WHERE id = 'server-worker'"))
        upsert_setting = text(
            "INSERT INTO settings (key, value) VALUES (:key, :value) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ).bindparams(bindparam("value", type_=JSONB))
        connection.execute(upsert_setting, [
            {"key": "folder_dialog.servers", "value": [{"name": "Media", "address": "srv"}]},
            {"key": "folder_dialog.credentials", "value": {"srv": {"username": "alice", "password": "mount-secret"}}},
        ])
        connection.execute(
            text("UPDATE assets SET metadata = :metadata WHERE id = :asset_id").bindparams(
                bindparam("metadata", type_=JSONB)
            ),
            {"metadata": {"path": job_path}, "asset_id": asset_id},
        )
        request_share_check(connection, worker_id, r"\\srv\media", mount_path, created_at)
        create_fs_request(connection, worker_id, "/data/local", True, created_at)
        create_scan_request(connection, worker_id, workflow_id, "watch", "Watch", created_at, {
            "path": {"location": "network", "path": r"\\srv\media\watch"},
            "include": "mxf", "exclude": "tmp", "wait_s": 5, "recursive": True,
        }, created_at)

    with caplog.at_level(logging.DEBUG):
        response = api_client.post(
            "/api/v1/worker/poll", headers=_headers(worker_id),
            json={"worker_id": worker_id, "availability_revision": 0},
        )

    assert response.status_code == 200
    payload = response.json()
    expected = [{"server": "srv", "username": "alice", "password": "mount-secret", "shares": ["media"]}]
    [job] = payload["jobs"]
    assert job["assets"][0]["path"] == f"{local_share_path(server, share)}/{relative_path}"
    assert job["credentials"] == [{**expected[0], "server": server, "shares": [share]}]
    fs_by_path = {entry["path"]: entry for entry in payload["fs"]}
    assert fs_by_path[mount_path]["purpose"] == "share_check"
    assert fs_by_path[mount_path]["credentials"] == expected
    assert "credentials" not in fs_by_path["/data/local"]
    [scan] = payload["scan"]
    assert scan["path"] == f"{mount_path}/watch"
    assert scan["credentials"] == expected
    assert "mount-secret" not in caplog.text
