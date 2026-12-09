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

def test_invalid_transcode_settings_fail_asset_and_tick_assigns_next_module(db_engine):
    bad_watch = _module("bad-watch", "watchfolder", "Watchfolder")
    good_watch = _module("good-watch", "watchfolder", "Watchfolder")
    transcode = _module("transcode", "transcode", "Transcode")
    transcode["settings"] = {
        "renditions": [{"id": "r_one", "name": "Proxy", "profile": "unknown_profile"}],
    }
    copy = _module("copy", "copy_file", "Kopieren")
    workflow_id = _workflow(
        db_engine,
        [bad_watch, good_watch, transcode, copy],
        [
            _connection("bad-watch", "success", "transcode"),
            _connection("good-watch", "success", "copy"),
        ],
    )
    _asset(db_engine, workflow_id, "bad-profile", current_module_id="transcode", list_position=1)
    _asset(db_engine, workflow_id, "valid-asset", current_module_id="copy", list_position=2)
    _worker(db_engine, capabilities=["transcode", "copy_file"], skills=["transcode", "copy_file"])

    _step(db_engine, assign_jobs, NOW, EngineConfig())

    failed = _asset_row(db_engine, "bad-profile")
    error_texts = [row["text"] for row in _history(db_engine, "bad-profile")]
    assert failed["status"] == "failed"
    assert any("Einstellungen für den Job ungültig: " in value for value in error_texts)
    assert _asset_row(db_engine, "valid-asset")["step_status"] == "running"
    jobs = _rows(db_engine, "SELECT module_id FROM jobs WHERE workflow_id = :id", id=workflow_id)
    assert jobs == [{"module_id": "copy"}]

    history_count = len(_history(db_engine, "bad-profile"))
    assert _step(db_engine, assign_jobs, NOW + timedelta(seconds=1), EngineConfig()) == 0
    assert len(_history(db_engine, "bad-profile")) == history_count


def test_schedule_waiting_still_processes_running_job_failures(db_engine):
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET schedule_waiting = true WHERE id = :id"), {"id": workflow_id})
    _asset(db_engine, workflow_id, "running-asset", step_status="running")
    _worker(db_engine, "silent", last_seen=NOW - timedelta(seconds=31))
    _job(db_engine, workflow_id, job_id="running-job", asset_id="running-asset", worker_id="silent")

    count = _step(db_engine, fail_lost_workers, NOW, EngineConfig(worker_timeout_s=30))

    assert count >= 1
    assert _job_row(db_engine, "running-job")["status"] == "interrupted"

def test_enter_only_running_workflows(db_engine):
    inactive_id = _workflow(db_engine, active=False)
    pausing_id = _workflow(db_engine, active=False, pausing=True)
    _asset(db_engine, inactive_id, "inactive-asset", status="pending", current_module_id=None, step_status=None)
    _asset(db_engine, pausing_id, "pausing-asset", status="pending", current_module_id=None, step_status=None)

    assert _step(db_engine, advance_assets, NOW) == 0
    assert _asset_row(db_engine, "inactive-asset")["status"] == "pending"
    assert _asset_row(db_engine, "pausing-asset")["status"] == "pending"

def test_wait_module_uses_engine_jobs_and_individual_deadlines(db_engine):
    workflow_id = _workflow(
        db_engine,
        [_module("watch", "watchfolder"), _module("wait", "wait"), _module("copy", "copy_file")],
        [_connection("watch", "success", "wait"), _connection("wait", "success", "copy")],
    )
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflow_modules SET settings = '{\"wait_s\": 5}'::jsonb WHERE workflow_id = :id AND id = 'wait'"),
            {"id": workflow_id},
        )
    _asset(db_engine, workflow_id, "first", current_module_id="wait", step_status="waiting")

    assert _step(db_engine, advance_assets, NOW) == 1
    first = _rows(db_engine, "SELECT * FROM jobs WHERE worker_id IS NULL")[0]
    assert first["status"] == "running"
    assert _asset_row(db_engine, "first")["wait_until"] == NOW + timedelta(seconds=5)

    _asset(db_engine, workflow_id, "second", current_module_id="wait", step_status="waiting", list_position=2)
    assert _step(db_engine, advance_assets, NOW + timedelta(seconds=3)) == 1
    wait_until = {row["asset_id"]: row["wait_until"] for row in _rows(
        db_engine,
        "SELECT a.id AS asset_id, a.wait_until FROM assets AS a WHERE a.workflow_id = :id ORDER BY a.id",
        id=workflow_id,
    )}
    assert wait_until == {"first": NOW + timedelta(seconds=5), "second": NOW + timedelta(seconds=8)}

    assert _step(db_engine, advance_assets, NOW + timedelta(seconds=6)) == 1
    assert _job_row(db_engine, first["id"])["status"] == "succeeded"
    assert (_asset_row(db_engine, "first")["current_module_id"], _asset_row(db_engine, "first")["step_status"]) == ("copy", "waiting")
    assert _asset_row(db_engine, "second")["step_status"] == "running"

def test_due_legacy_wait_without_engine_job_uses_old_route(db_engine):
    workflow_id = _workflow(
        db_engine,
        [_module("watch", "watchfolder"), _module("wait", "wait"), _module("copy", "copy_file")],
        [_connection("watch", "success", "wait"), _connection("wait", "success", "copy")],
    )
    _asset(db_engine, workflow_id, current_module_id="wait", step_status="running", wait_until=NOW)

    assert _step(db_engine, advance_assets, NOW) == 1
    assert _asset_row(db_engine, "asset-1")["current_module_id"] == "copy"
    assert _history(db_engine, "asset-1")[0]["text"] == "Wartezeit abgelaufen"

def test_schedule_waiting_blocks_engine_work_until_schedule_starts(db_engine):
    workflow_id = _workflow(
        db_engine,
        [_module("watch", "watchfolder"), _module("wait", "wait"), _module("copy", "copy_file")],
        [_connection("watch", "success", "wait"), _connection("wait", "success", "copy")],
    )
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflow_modules SET settings = '{\"wait_s\": 5}'::jsonb WHERE workflow_id = :id AND id = 'wait'"),
            {"id": workflow_id},
        )
        connection.execute(text("UPDATE workflows SET schedule_waiting = true WHERE id = :id"), {"id": workflow_id})
    _asset(db_engine, workflow_id, "worker-asset", current_module_id="copy", step_status="waiting")
    _asset(db_engine, workflow_id, "wait-asset", current_module_id="wait", step_status="waiting", list_position=2)
    _worker(db_engine, capabilities=["copy_file"])

    assert _step(db_engine, advance_assets, NOW) == 0
    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(db_engine, "SELECT id FROM jobs WHERE workflow_id = :id", id=workflow_id) == []
    assert _asset_row(db_engine, "wait-asset")["step_status"] == "waiting"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET schedule_waiting = false WHERE id = :id"), {"id": workflow_id})
    assert _step(db_engine, advance_assets, NOW) == 1
    assert _asset_row(db_engine, "wait-asset")["step_status"] == "running"
    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    jobs = _rows(db_engine, "SELECT worker_id, status FROM jobs WHERE workflow_id = :id", id=workflow_id)
    assert len(jobs) == 2
    assert sum(job["worker_id"] is None and job["status"] == "running" for job in jobs) == 1
    assert sum(job["worker_id"] == "worker-1" and job["status"] == "assigned" for job in jobs) == 1
