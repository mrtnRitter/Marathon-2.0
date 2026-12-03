"""Tests for waiting on server-worker jobs before applying updates."""

import json
from datetime import datetime, timezone
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

import marathon.server.updates as update_service
from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.updates import UpdateWaiter, recover_on_start
from api_worker_helpers import _job, _worker, _row


def _server_job(db_engine, status):
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
    return _job(db_engine, "server-worker", status=status)


def _write_state(directory, state):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "state.json").write_text(json.dumps(state), encoding="utf-8")


def _wait_for(predicate, timeout_s=2.0):
    deadline = monotonic() + timeout_s
    while monotonic() < deadline:
        if predicate():
            return True
        sleep(0.01)
    return predicate()


def test_waiter_waits_for_server_worker_jobs_then_requests_update(db_engine, tmp_path):
    job_id, _, _ = _server_job(db_engine, "assigned")
    update_dir = tmp_path / "updates"
    _write_state(update_dir, {"version": "2.1.0", "state": "waiting"})
    requested = Event()
    calls = []
    waiter = UpdateWaiter(lambda: db_engine, update_dir, lambda: (calls.append(True), requested.set()), 0.05)
    waiter.start()
    waiter.start()

    assert not requested.wait(0.2)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET status = 'succeeded' WHERE id = :id"), {"id": job_id})

    assert requested.wait(2.0)
    sleep(0.15)
    assert calls == [True]
    assert json.loads((update_dir / "state.json").read_text(encoding="utf-8"))["state"] == "installing"
    assert waiter.stop()


def test_waiter_retries_database_errors(db_engine, tmp_path, caplog):
    update_dir = tmp_path / "updates"
    _write_state(update_dir, {"version": "2.1.0", "state": "waiting"})
    requested = Event()
    provider_calls = []

    def engine_provider():
        provider_calls.append(True)
        if len(provider_calls) == 1:
            raise SQLAlchemyError("database unavailable")
        return db_engine

    waiter = UpdateWaiter(engine_provider, update_dir, requested.set, 0.05)
    waiter.start()

    assert requested.wait(2.0)
    assert len(provider_calls) >= 2
    assert "Update-Wartedienst konnte Jobs nicht prüfen" in caplog.text
    assert waiter.stop()


def test_waiter_discards_database_result_after_stop(db_engine, tmp_path):
    update_dir = tmp_path / "updates"
    state_path = update_dir / "state.json"
    state = {"version": "2.1.0", "state": "waiting"}
    _write_state(update_dir, state)
    provider_entered = Event()
    release_provider = Event()
    requested = Event()

    def engine_provider():
        provider_entered.set()
        assert release_provider.wait(2.0)
        return db_engine

    waiter = UpdateWaiter(engine_provider, update_dir, requested.set, 0.05)
    waiter.start()
    assert provider_entered.wait(1.0)

    started = monotonic()
    assert not waiter.stop(timeout_s=0.2)
    assert monotonic() - started < 0.5

    release_provider.set()
    assert waiter.stop(timeout_s=1.0)
    assert not requested.is_set()
    assert json.loads(state_path.read_text(encoding="utf-8")) == state


def test_waiter_requests_update_after_stopping_after_installing_state(db_engine, tmp_path, monkeypatch):
    update_dir = tmp_path / "updates"
    _write_state(update_dir, {"version": "2.1.0", "state": "waiting"})
    requested = Event()
    waiter = UpdateWaiter(lambda: db_engine, update_dir, requested.set, 0.01)
    original_write_state = update_service._write_state

    def write_state_then_stop(directory, state):
        original_write_state(directory, state)
        waiter._stop_event.set()

    monkeypatch.setattr(update_service, "_write_state", write_state_then_stop)
    waiter.start()

    assert requested.wait(2.0)
    assert waiter.stop(timeout_s=1.0)
    assert json.loads((update_dir / "state.json").read_text(encoding="utf-8"))["state"] == "installing"


def test_waiter_stops_when_pending_state_is_removed(db_engine, tmp_path):
    _server_job(db_engine, "running")
    update_dir = tmp_path / "updates"
    state_path = update_dir / "state.json"
    _write_state(update_dir, {"version": "2.1.0", "state": "waiting"})
    requested = Event()
    waiter = UpdateWaiter(lambda: db_engine, update_dir, requested.set, 0.05)
    waiter.start()
    sleep(0.08)
    state_path.unlink()

    sleep(0.15)
    assert not requested.is_set()
    assert waiter.stop()


def test_waiter_stop_interrupts_wait(db_engine, tmp_path):
    _server_job(db_engine, "running")
    update_dir = tmp_path / "updates"
    _write_state(update_dir, {"version": "2.1.0", "state": "waiting"})
    waiter = UpdateWaiter(lambda: db_engine, update_dir, lambda: None, interval_s=10.0)
    waiter.start()
    started = monotonic()

    assert waiter.stop(timeout_s=0.5)
    assert monotonic() - started < 1.0


@pytest.mark.parametrize(
    "existing_result",
    [
        None,
        {"version": "2.0.9", "ok": True, "message": "Older update"},
        {"version": "2.1.0", "ok": True, "message": "Already applied", "applied": True},
    ],
)
def test_recover_installing_update_records_failure_and_restores_worker(db_engine, tmp_path, existing_result):
    _worker(db_engine, "server-worker", status="draining")
    update_dir = tmp_path / "updates"
    _write_state(update_dir, {"version": "2.1.0", "state": "installing", "server_worker_status": "ready"})
    (update_dir / "staged").mkdir()
    (update_dir / "staged" / "payload").touch()
    if existing_result is not None:
        (update_dir / "result.json").write_text(json.dumps(existing_result), encoding="utf-8")

    recover_on_start(db_engine, update_dir, datetime(2026, 12, 3, 4, 5, 6, tzinfo=timezone.utc))

    result = json.loads((update_dir / "result.json").read_text(encoding="utf-8"))
    assert result == {
        "version": "2.1.0", "ok": False,
        "message": "Update auf 2.1.0 wurde nicht installiert",
        "finished_at": "2026-12-03T04:05:06Z",
        "server_worker_status": "ready", "applied": True,
    }
    assert not (update_dir / "staged").exists()
    assert not (update_dir / "state.json").exists()
    assert _row(db_engine, "workers", "id", "server-worker")["status"] == "ready"


def test_recover_installing_update_applies_saved_success_result(db_engine, tmp_path):
    _worker(db_engine, "server-worker", status="draining")
    update_dir = tmp_path / "updates"
    _write_state(update_dir, {"version": "2.1.0", "state": "installing", "server_worker_status": "ready"})
    (update_dir / "staged").mkdir()
    (update_dir / "staged" / "payload").touch()
    result = {
        "version": "2.1.0", "ok": True, "message": "Update installiert",
        "finished_at": "2026-12-03T04:05:06Z", "server_worker_status": "ready",
    }
    (update_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")

    recover_on_start(db_engine, update_dir, datetime(2026, 12, 3, 4, 5, 6, tzinfo=timezone.utc))

    assert json.loads((update_dir / "result.json").read_text(encoding="utf-8")) == {**result, "applied": True}
    assert _row(db_engine, "workers", "id", "server-worker")["status"] == "ready"
    assert not (update_dir / "staged").exists()
    assert not (update_dir / "state.json").exists()


def test_recover_unapplied_result_restores_worker_status(db_engine, tmp_path):
    _worker(db_engine, "server-worker", status="draining")
    update_dir = tmp_path / "updates"
    update_dir.mkdir()
    result = {
        "version": "2.1.0", "ok": True, "message": "Update installiert",
        "finished_at": "2026-12-03T04:05:06Z", "server_worker_status": "ready",
    }
    (update_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")

    recover_on_start(db_engine, update_dir, datetime.now(timezone.utc))

    assert _row(db_engine, "workers", "id", "server-worker")["status"] == "ready"
    assert json.loads((update_dir / "result.json").read_text(encoding="utf-8")) == {**result, "applied": True}


def test_recover_leaves_waiting_state_unchanged(db_engine, tmp_path):
    update_dir = tmp_path / "updates"
    state = {"version": "2.1.0", "state": "waiting", "requested_at": "2026-12-03T04:05:06Z"}
    _write_state(update_dir, state)

    recover_on_start(db_engine, update_dir, datetime.now(timezone.utc))

    assert json.loads((update_dir / "state.json").read_text(encoding="utf-8")) == state


def test_main_returns_update_exit_code_when_update_is_requested(tmp_path, monkeypatch):
    from marathon.server import __main__ as server_main

    app = SimpleNamespace(state=SimpleNamespace())
    config = SimpleNamespace(
        host="127.0.0.1", port=8080, engine=None, server_worker=None,
        worker_client=SimpleNamespace(require_admin_approval=True),
        edit_lock=SimpleNamespace(ttl_s=120), instance=SimpleNamespace(role="prod"),
        packages=SimpleNamespace(trusted_keys=()),
    )
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").touch()
    monkeypatch.setattr(server_main, "load_server_config", lambda: config)
    monkeypatch.setattr(server_main, "default_static_dir", static_dir)
    monkeypatch.setattr(server_main, "create_app", lambda **kwargs: app)

    def request_update_on_serve(app, host, port):
        app.state.request_update = lambda: setattr(app.state, "update_requested", True)
        app.state.request_update()

    monkeypatch.setattr(server_main, "serve", request_update_on_serve)

    assert server_main.main() == 76
