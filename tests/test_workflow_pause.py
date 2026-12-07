"""Engine-level tests for pausing and resuming workflows."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph, set_workflow_active
from marathon.server.engine.jobs import apply_job_result, request_pause
from marathon.server.engine.tick import advance_assets, assign_jobs, fail_lost_workers, finish_pausing


# CONFIG
_NOW = datetime(2025, 3, 4, 12, 0, tzinfo=timezone.utc)


# FUNC
def _module(module_id: str, type_id: str, settings: dict | None = None) -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": module_id,
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": settings or {},
        "locked": False,
    }


def _connection(source: str, output: str, target: str) -> dict:
    return {"source_module_id": source, "source_output_id": output, "target_module_id": target}


def _workflow(
    db_engine,
    *,
    wait: bool = False,
    active: bool = True,
    pausing: bool = False,
    paused: bool = False,
    schedule: bool = False,
) -> str:
    if wait:
        modules = [
            _module("source", "pause_test_source"),
            _module("wait", "pause_test_wait", {"wait_s": 10}),
            _module("copy", "pause_test_worker"),
            _module("move", "pause_test_worker"),
        ]
        connections = [
            _connection("source", "success", "wait"),
            _connection("wait", "success", "copy"),
            _connection("copy", "success", "move"),
        ]
    else:
        modules = [
            _module("source", "pause_test_source"),
            _module("copy", "pause_test_worker"),
            _module("move", "pause_test_worker"),
        ]
        connections = [
            _connection("source", "success", "copy"),
            _connection("copy", "success", "move"),
        ]
    with db_engine.begin() as connection:
        extra_types = [
            {
                "id": "pause_test_source", "name": "Pause source", "category": "Test", "icon": "x",
                "description": "", "has_input": False, "outputs": [{"id": "success", "label": "Success"}],
                "settings": [], "sort_order": 999, "execution": "none",
            },
            {
                "id": "pause_test_worker", "name": "Pause worker", "category": "Test", "icon": "x",
                "description": "", "has_input": True,
                "outputs": [{"id": "success", "label": "Success"}, {"id": "error", "label": "Error"}],
                "settings": [], "sort_order": 1000, "execution": "worker",
            },
            {
                "id": "pause_test_wait", "name": "Pause wait", "category": "Test", "icon": "x",
                "description": "", "has_input": True, "outputs": [{"id": "success", "label": "Success"}],
                "settings": [{"key": "wait_s", "label": "Duration", "type": "number", "default": 1}],
                "sort_order": 1001, "execution": "engine",
            },
        ]
        sync_module_types(connection, [*load_catalog(), *extra_types])
        workflow_id = create_workflow(connection, f"Pause {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
        connection.execute(
            text(
                "UPDATE workflows SET active = :active, pausing = :pausing, paused = :paused, "
                "schedule_every = CASE WHEN :schedule THEN 2 ELSE NULL END, "
                "schedule_unit = CASE WHEN :schedule THEN 'hours' ELSE NULL END, "
                "schedule_start = CASE WHEN :schedule THEN :now ELSE NULL END, "
                "next_run_at = CASE WHEN :schedule THEN :next_run ELSE NULL END, "
                "schedule_waiting = :schedule_waiting, run_started_at = :run_started_at WHERE id = :id"
            ),
            {
                "id": workflow_id,
                "active": active,
                "pausing": pausing,
                "paused": paused,
                "schedule": schedule,
                "now": _NOW,
                "next_run": _NOW + timedelta(hours=2),
                "schedule_waiting": schedule,
                "run_started_at": _NOW if schedule else None,
            },
        )
    return workflow_id


def _worker(db_engine, worker_id: str = "worker-1", *, last_seen: datetime = _NOW) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workers (id, name, status, online, approved, client_available, "
                "skills, capabilities, last_seen) VALUES (:id, 'Worker', 'ready', true, true, true, "
                "CAST(:skills AS jsonb), CAST(:capabilities AS jsonb), :last_seen) ON CONFLICT (id) DO NOTHING"
            ),
            {
                "id": worker_id,
                "skills": '["pause_test_worker"]',
                "capabilities": '["pause_test_worker"]',
                "last_seen": last_seen,
            },
        )


def _asset(
    db_engine,
    workflow_id: str,
    *,
    asset_id: str = "asset-1",
    module_id: str = "copy",
    status: str = "in_progress",
    step_status: str = "running",
    attempts: int = 0,
    wait_until: datetime | None = None,
) -> None:
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, "
        "attempts, wait_until, metadata) VALUES (:id, :workflow_id, :name, :status, :module_id, "
        ":step_status, :attempts, :wait_until, :metadata)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": asset_id,
                "workflow_id": workflow_id,
                "name": f"{asset_id}.mov",
                "status": status,
                "module_id": module_id,
                "step_status": step_status,
                "attempts": attempts,
                "wait_until": wait_until,
                "metadata": {"path": f"/data/{asset_id}.mov"},
            },
        )


def _job(
    db_engine,
    workflow_id: str,
    *,
    job_id: str = "job-1",
    status: str = "running",
    worker_id: str | None = "worker-1",
    asset_id: str = "asset-1",
    module_id: str = "copy",
) -> None:
    if worker_id is not None:
        _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, "
                "version, settings, created_at, started_at, pickup_deadline) "
                "VALUES (:job_id, :workflow_id, :module_id, :status, :worker_id, 1, :type_id, 1, "
                "'{}'::jsonb, :now, :started_at, :deadline)"
            ),
            {
                "job_id": job_id,
                "workflow_id": workflow_id,
                "module_id": module_id,
                "status": status,
                "worker_id": worker_id,
                "type_id": "pause_test_wait" if worker_id is None else "pause_test_worker",
                "now": _NOW,
                "started_at": _NOW if status in {"running", "cancelling"} else None,
                "deadline": _NOW + timedelta(seconds=30),
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :id)"),
            {"job_id": job_id, "id": asset_id},
        )


def _row(db_engine, query: str, **params) -> dict:
    with db_engine.connect() as connection:
        return dict(connection.execute(text(query), params).mappings().one())


# TESTS
def test_deleted_workflow_is_not_advanced(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, asset_id="deleted-pending", module_id=None, status="pending", step_status=None)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET deleted_at = :now WHERE id = :id"),
            {"id": workflow_id, "now": _NOW},
        )
        assert advance_assets(connection, _NOW, EngineConfig()) == 0

    assert _row(db_engine, "SELECT status FROM assets WHERE id = 'deleted-pending'")["status"] == "pending"


def test_running_worker_finishes_then_pauses_without_assigning_more_jobs(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _job(db_engine, workflow_id)

    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, _NOW)
    assert _row(db_engine, "SELECT active, pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "active": False, "pausing": True, "paused": False,
    }
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'job-1'")["status"] == "running"

    with db_engine.begin() as connection:
        assert apply_job_result(
            connection,
            "job-1",
            "worker-1",
            {"outcome": "result", "output": "success", "log": []},
            _NOW,
            3,
        )
    asset = _row(db_engine, "SELECT status, current_module_id, step_status FROM assets WHERE id = 'asset-1'")
    assert (asset["status"], asset["current_module_id"], asset["step_status"]) == ("in_progress", "move", "waiting")
    with db_engine.begin() as connection:
        assert assign_jobs(connection, _NOW, EngineConfig()) == 0
        assert finish_pausing(connection) == 1
    assert _row(db_engine, "SELECT active, pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "active": False, "pausing": False, "paused": True,
    }


def test_pause_cancels_assigned_worker_job_without_incrementing_attempts(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, attempts=4)
    _job(db_engine, workflow_id, status="assigned")

    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, _NOW)
    job = _row(db_engine, "SELECT status FROM jobs WHERE id = 'job-1'")["status"]
    asset = _row(db_engine, "SELECT status, current_module_id, step_status, attempts FROM assets WHERE id = 'asset-1'")
    assert job == "cancelled"
    assert (asset["status"], asset["current_module_id"], asset["step_status"], asset["attempts"]) == (
        "in_progress", "copy", "waiting", 4,
    )
    assert _row(db_engine, "SELECT pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "pausing": False, "paused": True,
    }



def test_cancelling_worker_job_stays_active_while_pausing(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, asset_id="asset-2")
    _job(db_engine, workflow_id, job_id="job-2", status="cancelling", asset_id="asset-2")

    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, _NOW)
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'job-2'")["status"] == "cancelling"
    assert _row(db_engine, "SELECT pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "pausing": True, "paused": False,
    }


def test_pausing_wait_module_advances_only_after_deadline_then_finishes(db_engine):
    workflow_id = _workflow(db_engine, wait=True)
    due_at = _NOW + timedelta(seconds=10)
    _asset(db_engine, workflow_id, module_id="wait", step_status="running", wait_until=due_at)
    _job(db_engine, workflow_id, status="running", worker_id=None, module_id="wait")
    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, _NOW)

    with db_engine.begin() as connection:
        assert advance_assets(connection, _NOW + timedelta(seconds=9), EngineConfig()) == 0
    asset = _row(db_engine, "SELECT current_module_id, step_status, wait_until FROM assets WHERE id = 'asset-1'")
    assert (asset["current_module_id"], asset["step_status"], asset["wait_until"]) == ("wait", "running", due_at)
    assert _row(db_engine, "SELECT pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "pausing": True, "paused": False,
    }

    with db_engine.begin() as connection:
        assert advance_assets(connection, due_at, EngineConfig()) == 1
        assert finish_pausing(connection) == 1
    asset = _row(db_engine, "SELECT current_module_id, step_status, wait_until FROM assets WHERE id = 'asset-1'")
    assert (asset["current_module_id"], asset["step_status"], asset["wait_until"]) == ("copy", "waiting", None)
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'job-1'")["status"] == "succeeded"
    assert _row(db_engine, "SELECT pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "pausing": False, "paused": True,
    }


def test_pending_assets_stay_pending_while_pausing_and_paused(db_engine):
    workflow_id = _workflow(db_engine, active=False, pausing=True)
    _asset(db_engine, workflow_id, asset_id="pending-1", module_id=None, status="pending", step_status=None)
    with db_engine.begin() as connection:
        assert advance_assets(connection, _NOW, EngineConfig()) == 0
        assert assign_jobs(connection, _NOW, EngineConfig()) == 0
        assert finish_pausing(connection) == 1
        assert advance_assets(connection, _NOW, EngineConfig()) == 0
        assert assign_jobs(connection, _NOW, EngineConfig()) == 0
    assert _row(db_engine, "SELECT status FROM assets WHERE id = 'pending-1'")["status"] == "pending"
    assert _row(db_engine, "SELECT paused FROM workflows WHERE id = :id", id=workflow_id)["paused"] is True


def test_start_while_pausing_resumes_without_interrupting_running_job(db_engine):
    workflow_id = _workflow(db_engine, active=False, pausing=True)
    _asset(db_engine, workflow_id)
    _job(db_engine, workflow_id)

    with db_engine.begin() as connection:
        assert set_workflow_active(connection, workflow_id, True)
    assert _row(db_engine, "SELECT active, pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "active": True, "pausing": False, "paused": False,
    }
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'job-1'")["status"] == "running"


def test_start_from_paused_preserves_schedule_and_stopped_start_resets_run_state(db_engine):
    paused_id = _workflow(db_engine, active=False, paused=True, schedule=True)
    stopped_id = _workflow(db_engine, active=False, schedule=True)
    with db_engine.begin() as connection:
        assert set_workflow_active(connection, paused_id, True)
        assert set_workflow_active(connection, stopped_id, True)

    paused = _row(
        db_engine,
        "SELECT active, pausing, paused, schedule_waiting, run_started_at FROM workflows WHERE id = :id",
        id=paused_id,
    )
    assert paused == {
        "active": True, "pausing": False, "paused": False, "schedule_waiting": True, "run_started_at": _NOW,
    }
    stopped = _row(
        db_engine,
        "SELECT active, pausing, paused, schedule_waiting, run_started_at FROM workflows WHERE id = :id",
        id=stopped_id,
    )
    assert stopped == {
        "active": True, "pausing": False, "paused": False, "schedule_waiting": True, "run_started_at": None,
    }


def test_start_while_active_is_noop_and_pause_on_paused_or_stopped_is_noop(db_engine):
    active_id = _workflow(db_engine, schedule=True)
    paused_id = _workflow(db_engine, active=False, paused=True, schedule=True)
    stopped_id = _workflow(db_engine, active=False, schedule=True)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET schedule_waiting = false WHERE id = :id"), {"id": active_id})
        before = connection.execute(
            text("SELECT updated_at, schedule_waiting, run_started_at FROM workflows WHERE id = :id"), {"id": active_id}
        ).mappings().one()
        assert set_workflow_active(connection, active_id, True)
        after = connection.execute(
            text("SELECT updated_at, schedule_waiting, run_started_at FROM workflows WHERE id = :id"), {"id": active_id}
        ).mappings().one()
        assert dict(after) == dict(before)
        for workflow_id in (paused_id, stopped_id):
            before_pause = dict(connection.execute(
                text("SELECT active, pausing, paused, updated_at, schedule_waiting, run_started_at "
                     "FROM workflows WHERE id = :id"), {"id": workflow_id}
            ).mappings().one())
            assert request_pause(connection, workflow_id, _NOW + timedelta(days=1))
            after_pause = dict(connection.execute(
                text("SELECT active, pausing, paused, updated_at, schedule_waiting, run_started_at "
                     "FROM workflows WHERE id = :id"), {"id": workflow_id}
            ).mappings().one())
            assert after_pause == before_pause
        assert request_pause(connection, "missing-workflow", _NOW) is False
        assert set_workflow_active(connection, "missing-workflow", True) is False


def test_lost_worker_during_pausing_finishes_job_and_allows_pause_to_complete(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, last_seen=_NOW - timedelta(minutes=1))
    _job(db_engine, workflow_id)
    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, _NOW)
        assert connection.execute(text("SELECT status FROM jobs WHERE id = 'job-1'")).scalar_one() == "running"
        assert fail_lost_workers(connection, _NOW, EngineConfig(worker_timeout_s=30)) >= 1
        assert finish_pausing(connection) == 1

    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'job-1'")["status"] == "interrupted"
    assert _row(db_engine, "SELECT pausing, paused FROM workflows WHERE id = :id", id=workflow_id) == {
        "pausing": False, "paused": True,
    }
