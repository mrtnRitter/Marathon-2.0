"""Tests for the release engine tick and runner."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.jobs import apply_job_result
from marathon.server.engine.tick import (
    EngineRunner,
    advance_assets,
    assign_jobs,
    expire_pickups,
    fail_lost_workers,
    finish_pausing,
    run_engine_tick,
)


# CONFIG

from engine_helpers import NOW, _connection, _module

# FUNC

def _workflow(
    db_engine,
    modules: list[dict] | None = None,
    connections: list[dict] | None = None,
    *,
    active: bool = True,
    pausing: bool = False,
) -> str:
    modules = modules or [
        _module("watch", "watchfolder", "Watchfolder"),
        _module("copy", "copy_file", "Kopieren"),
        _module("move", "move_file", "Verschieben"),
    ]
    connections = connections if connections is not None else [
        _connection("watch", "success", "copy"),
        _connection("copy", "success", "move"),
    ]
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Tick test {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
        connection.execute(
            text("UPDATE workflows SET active = :active, pausing = :pausing WHERE id = :id"),
            {"id": workflow_id, "active": active, "pausing": pausing},
        )
    return workflow_id

def _asset(
    db_engine,
    workflow_id: str,
    asset_id: str = "asset-1",
    *,
    status: str = "in_progress",
    current_module_id: str | None = "copy",
    step_status: str | None = "waiting",
    metadata: dict | None = None,
    attempts: int = 0,
    wait_until: datetime | None = None,
    list_position: int = 1,
) -> None:
    metadata = {"path": f"/data/{asset_id}.mov"} if metadata is None else metadata
    statement = text(
        "INSERT INTO assets "
        "(id, workflow_id, name, status, current_module_id, step_status, metadata, attempts, wait_until, list_position) "
        "VALUES (:id, :workflow_id, :name, :status, :current_module_id, :step_status, :metadata, "
        ":attempts, :wait_until, :list_position)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": asset_id,
                "workflow_id": workflow_id,
                "name": f"{asset_id}.mov",
                "status": status,
                "current_module_id": current_module_id,
                "step_status": step_status,
                "metadata": metadata,
                "attempts": attempts,
                "wait_until": wait_until,
                "list_position": list_position,
            },
        )

def _worker(
    db_engine,
    worker_id: str = "worker-1",
    *,
    name: str = "GPU",
    status: str = "ready",
    capabilities: list[str] | None = None,
    skills: list[str] | None = None,
    online: bool = True,
    last_seen: datetime | None = NOW,
    created_at: datetime = NOW,
) -> None:
    capabilities = ["copy_file", "move_file"] if capabilities is None else capabilities
    skills = capabilities if skills is None else skills
    statement = text(
        "INSERT INTO workers "
        "(id, name, status, online, skills, capabilities, last_seen, created_at) "
        "VALUES (:id, :name, :status, :online, :skills, :capabilities, :last_seen, :created_at) "
        "ON CONFLICT (id) DO NOTHING"
    ).bindparams(bindparam("skills", type_=JSONB), bindparam("capabilities", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": worker_id,
                "name": name,
                "status": status,
                "online": online,
                "skills": skills,
                "capabilities": capabilities,
                "last_seen": last_seen,
                "created_at": created_at,
            },
        )

def _job(
    db_engine,
    workflow_id: str,
    *,
    job_id: str = "job-1",
    asset_id: str = "asset-1",
    module_id: str = "copy",
    worker_id: str = "worker-1",
    status: str = "running",
    created_at: datetime = NOW,
    pickup_deadline: datetime | None = NOW + timedelta(seconds=10),
) -> None:
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
                "settings, pickup_deadline, created_at, started_at) "
                "VALUES (:id, :workflow_id, :module_id, :status, :worker_id, 1, :type_id, 1, '{}'::jsonb, "
                ":pickup_deadline, :created_at, :started_at)"
            ),
            {
                "id": job_id,
                "workflow_id": workflow_id,
                "module_id": module_id,
                "status": status,
                "worker_id": worker_id,
                "type_id": "copy_file" if module_id == "copy" else "move_file",
                "pickup_deadline": pickup_deadline,
                "created_at": created_at,
                "started_at": created_at if status in {"running", "cancelling"} else None,
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
            {"job_id": job_id, "asset_id": asset_id},
        )

def _rows(db_engine, query: str, **params) -> list[dict]:
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(query), params).mappings()]

def _asset_row(db_engine, asset_id: str) -> dict:
    return _rows(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]

def _job_row(db_engine, job_id: str) -> dict:
    return _rows(db_engine, "SELECT * FROM jobs WHERE id = :id", id=job_id)[0]

def _history(db_engine, asset_id: str) -> list[dict]:
    return _rows(
        db_engine,
        "SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id",
        id=asset_id,
    )

def _step(db_engine, function, *args) -> int:
    with db_engine.begin() as connection:
        return function(connection, *args)

def _job_counts(db_engine, workflow_ids: list[str]) -> dict[str, int]:
    return {
        workflow_id: count
        for workflow_id, count in (
            (row["workflow_id"], row["count"])
            for row in _rows(
                db_engine,
                "SELECT workflow_id, count(*) AS count FROM jobs WHERE workflow_id = ANY(:ids) "
                "AND status IN ('assigned', 'running', 'cancelling') GROUP BY workflow_id",
                ids=workflow_ids,
            )
        )
    }

# TESTS

def test_lost_worker_jobs(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "running-asset", step_status="running", attempts=0)
    _asset(db_engine, workflow_id, "assigned-asset", step_status="running", attempts=0)
    _asset(db_engine, workflow_id, "locked-asset", step_status="running", attempts=0)
    _worker(db_engine, "silent", last_seen=NOW - timedelta(seconds=31))
    _worker(db_engine, "locked", status="stopped", last_seen=NOW - timedelta(seconds=31))
    _job(db_engine, workflow_id, job_id="running-job", asset_id="running-asset", worker_id="silent")
    _job(db_engine, workflow_id, job_id="assigned-job", asset_id="assigned-asset", worker_id="silent", status="assigned")
    _job(db_engine, workflow_id, job_id="locked-job", asset_id="locked-asset", worker_id="locked")

    count = _step(db_engine, fail_lost_workers, NOW, EngineConfig(worker_timeout_s=30))

    assert count >= 3
    assert _job_row(db_engine, "running-job")["status"] == "interrupted"
    assert _job_row(db_engine, "running-job")["error"] == "Worker antwortet nicht"
    assert _job_row(db_engine, "assigned-job")["status"] == "cancelled"
    assert _job_row(db_engine, "assigned-job")["error"] == "Nicht abgeholt"
    assert _asset_row(db_engine, "assigned-asset")["step_status"] == "waiting"
    assert _job_row(db_engine, "locked-job")["status"] == "interrupted"
    assert _rows(db_engine, "SELECT status, online FROM workers WHERE id = 'silent'")[0] == {"status": "ready", "online": False}
    assert _rows(db_engine, "SELECT status FROM workers WHERE id = 'locked'")[0]["status"] == "stopped"

def test_expire_pickups(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, step_status="running")
    _job(db_engine, workflow_id, status="assigned", pickup_deadline=NOW - timedelta(seconds=1))

    assert _step(db_engine, expire_pickups, NOW) == 1
    assert _job_row(db_engine, "job-1")["status"] == "cancelled"
    assert _job_row(db_engine, "job-1")["error"] == "Nicht abgeholt"
    assert _asset_row(db_engine, "asset-1")["step_status"] == "waiting"
    assert _asset_row(db_engine, "asset-1")["attempts"] == 0

def test_finish_pausing(db_engine):
    workflow_id = _workflow(db_engine, active=False, pausing=True)

    assert _step(db_engine, finish_pausing) == 1
    assert _rows(db_engine, "SELECT pausing FROM workflows WHERE id = :id", id=workflow_id)[0]["pausing"] is False

def test_non_worker_module_fails(db_engine):
    custom_type = {
        "id": "engine_none_test",
        "name": "Nicht ausführbar",
        "category": "Test",
        "icon": "x",
        "description": "",
        "has_input": True,
        "outputs": [],
        "settings": [],
        "sort_order": 999,
        "execution": "none",
    }
    with db_engine.begin() as connection:
        sync_module_types(connection, [*load_catalog(), custom_type])
    workflow_id = _workflow(db_engine, [_module("none", "engine_none_test")], [])
    _asset(db_engine, workflow_id, current_module_id="none", step_status="waiting")

    assert _step(db_engine, advance_assets, NOW) == 1
    assert _asset_row(db_engine, "asset-1")["status"] == "failed"
    assert _history(db_engine, "asset-1")[0]["text"] == "Modul kann nicht ausgeführt werden: engine_none_test"

def test_asset_without_path_fails(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={})
    _worker(db_engine)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _asset_row(db_engine, "asset-1")["status"] == "failed"
    assert _history(db_engine, "asset-1")[0]["text"] == "Asset hat keine Datei"
    assert _rows(db_engine, "SELECT id FROM jobs") == []

def test_finish_worker_stops_only_without_active_jobs(db_engine):
    from marathon.server.engine import tick

    workflow_id = _workflow(db_engine)
    _worker(db_engine, "idle-stop", status="stopping")
    _worker(db_engine, "idle-drain", status="draining")
    for status in ("assigned", "running", "cancelling"):
        worker_id = f"stop-{status}"
        asset_id = f"asset-{status}"
        _worker(db_engine, worker_id, status="stopping")
        _asset(db_engine, workflow_id, asset_id, step_status="running")
        _job(
            db_engine,
            workflow_id,
            job_id=f"job-{status}",
            asset_id=asset_id,
            worker_id=worker_id,
            status=status,
        )

    assert _step(db_engine, tick.finish_worker_stops) == 2
    statuses = _rows(
        db_engine,
        "SELECT id, status FROM workers WHERE id IN ('idle-stop', 'idle-drain') OR id LIKE 'stop-%' ORDER BY id",
    )
    assert statuses == [
        {"id": "idle-drain", "status": "stopped"},
        {"id": "idle-stop", "status": "stopped"},
        {"id": "stop-assigned", "status": "stopping"},
        {"id": "stop-cancelling", "status": "stopping"},
        {"id": "stop-running", "status": "stopping"},
    ]

def test_step_error_does_not_stop_tick(db_engine, monkeypatch, caplog):
    from marathon.server.engine import tick

    calls = []
    monkeypatch.setattr(tick, "fail_lost_workers", lambda *args: calls.append("lost") or 1)

    def raise_error(*args):
        calls.append("expired")
        raise RuntimeError("test")

    monkeypatch.setattr(tick, "expire_pickups", raise_error)
    monkeypatch.setattr(tick, "finish_pausing", lambda *args: calls.append("paused") or 1)
    monkeypatch.setattr(tick, "finish_worker_stops", lambda *args: calls.append("stopped") or 1, raising=False)
    monkeypatch.setattr(tick, "run_watch_scans", lambda *args: calls.append("watch_scans") or 1)
    monkeypatch.setattr(tick, "advance_assets", lambda *args: calls.append("advanced") or 1)
    monkeypatch.setattr(tick, "assign_jobs", lambda *args: calls.append("assigned") or 1)

    with caplog.at_level("WARNING", logger="marathon.engine"):
        result = run_engine_tick(db_engine, NOW, EngineConfig())

    assert calls == ["lost", "expired", "paused", "stopped", "watch_scans", "advanced", "assigned"]
    assert result == {"lost": 1, "expired": 0, "paused": 1, "stopped": 1, "watch_scans": 1, "advanced": 1, "assigned": 1}
    assert "Engine-Schritt expired fehlgeschlagen (RuntimeError)" in caplog.text

def test_advisory_lock_skips_steps(db_engine):
    with db_engine.connect() as blocker:
        blocker.exec_driver_sql("BEGIN")
        blocker.execute(text("SELECT pg_advisory_xact_lock(hashtext('marathon.engine'))"))
        try:
            result = run_engine_tick(db_engine, NOW, EngineConfig())
        finally:
            blocker.rollback()

    assert result == {"lost": 0, "expired": 0, "paused": 0, "stopped": 0, "watch_scans": 0, "advanced": 0, "assigned": 0}

def test_runner_stop_is_prompt(db_engine, monkeypatch):
    from marathon.server.engine import tick

    called = Event()
    monkeypatch.setattr(tick, "run_engine_tick", lambda *args: called.set() or {})
    runner = EngineRunner(lambda: db_engine, EngineConfig(tick_interval_s=10), clock=lambda: NOW)
    runner.start()
    assert called.wait(1)
    started = monotonic()
    assert runner.stop()
    assert monotonic() - started < 1

@pytest.mark.parametrize(
    ("started_seconds_ago", "expected_job_status", "expected_online"),
    [(5, "running", True), (60, "interrupted", False)],
)
def test_lost_worker_grace_period_starts_with_engine(db_engine, started_seconds_ago, expected_job_status, expected_online):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "silent-asset", step_status="running")
    _worker(db_engine, "silent", last_seen=NOW - timedelta(minutes=10))
    _job(db_engine, workflow_id, job_id="silent-job", asset_id="silent-asset", worker_id="silent")

    started_at = NOW - timedelta(seconds=started_seconds_ago)
    count = _step(db_engine, fail_lost_workers, NOW, EngineConfig(worker_timeout_s=30), started_at)

    assert _job_row(db_engine, "silent-job")["status"] == expected_job_status
    assert _rows(db_engine, "SELECT online FROM workers WHERE id = 'silent'")[0]["online"] is expected_online
    assert bool(count) is (expected_job_status == "interrupted")


def test_runner_keeps_first_start_time_across_ticks(db_engine, monkeypatch):
    from marathon.server.engine import tick

    captured_started_at = []
    called = Event()

    def capture_tick(engine, now, config, started_at=None):
        captured_started_at.append(started_at)
        if len(captured_started_at) >= 2:
            called.set()
        return {}

    monkeypatch.setattr(tick, "run_engine_tick", capture_tick)
    clock_ticks = iter(range(100))
    runner = EngineRunner(
        lambda: db_engine,
        EngineConfig(tick_interval_s=0.01),
        clock=lambda: NOW + timedelta(seconds=next(clock_ticks)),
    )
    runner.start()

    assert called.wait(1)
    runner.start()
    assert runner._started_at == NOW
    assert runner.stop()
    assert len(captured_started_at) >= 2
    assert set(captured_started_at) == {NOW}

