"""Worker polling and shutdown API tests."""

import asyncio
from datetime import timedelta
from threading import Event, Thread
from time import monotonic, sleep

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.common.availability import default_availability
from marathon.server.config import EngineConfig
from api_worker_helpers import api_client, _batch_job, _headers, _job, _row, _worker, headers, now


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
        "job_id": job_id, "type_id": "copy_file", "settings": {},
        "assets": [
            {"id": asset_id, "name": f"{asset_id}.mov", "path": f"/media/{asset_id}.mov"}
            for asset_id in sorted(asset_ids)
        ],
    }
    assert _row(db_engine, "workers", "id", "worker-1")["online"] is True
    assert response.json()["cancel"] == []
    assert response.json()["status"] == "ready"
    assert response.json()["approved"] is True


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
