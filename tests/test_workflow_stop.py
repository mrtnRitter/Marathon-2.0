"""Engine-level tests for stopping workflows."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
import pytest

from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.asset_writes import reprocess_assets
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.jobs import apply_job_result, stop_workflow
from marathon.server.engine.tick import fail_lost_workers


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


def _workflow(db_engine, *, active: bool = True, pausing: bool = False, paused: bool = False) -> str:
    with db_engine.begin() as connection:
        extra_types = [
            {
                "id": "stop_test_source", "name": "Stop source", "category": "Test", "icon": "x",
                "description": "", "has_input": False, "outputs": [{"id": "success", "label": "Success"}],
                "settings": [], "sort_order": 999, "execution": "none",
            },
            {
                "id": "stop_test_worker", "name": "Stop worker", "category": "Test", "icon": "x",
                "description": "", "has_input": True,
                "outputs": [{"id": "success", "label": "Success"}, {"id": "error", "label": "Error"}],
                "settings": [], "sort_order": 1000, "execution": "worker",
            },
        ]
        sync_module_types(connection, [*load_catalog(), *extra_types])
        workflow_id = create_workflow(connection, f"Stop {uuid4().hex[:8]}", "")
        save_graph(
            connection,
            workflow_id,
            1,
            [_module("source", "stop_test_source"), _module("worker", "stop_test_worker"), _module("wait", "wait", {"wait_s": 60})],
            [_connection("source", "success", "worker")],
        )
        connection.execute(
            text(
                "UPDATE workflows SET active = :active, pausing = :pausing, paused = :paused, "
                "schedule_waiting = true, run_started_at = :now WHERE id = :id"
            ),
            {"id": workflow_id, "active": active, "pausing": pausing, "paused": paused, "now": _NOW},
        )
    return workflow_id


def _asset(
    db_engine,
    workflow_id: str,
    asset_id: str,
    *,
    status: str = "in_progress",
    module_id: str | None = "worker",
    step_status: str | None = "running",
    attempts: int = 0,
    wait_until: datetime | None = None,
) -> None:
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, attempts, "
        "wait_until, from_module_id, from_output_id, metadata) VALUES (:id, :workflow_id, :name, :status, "
        ":module_id, :step_status, :attempts, :wait_until, 'source', 'success', :metadata)"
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


def _worker(db_engine, worker_id: str, *, last_seen: datetime = _NOW) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workers (id, name, status, online, approved, client_available, skills, "
                "capabilities, last_seen) VALUES (:id, 'Worker', 'ready', true, true, true, "
                "CAST('[\"stop_test_worker\"]' AS jsonb), CAST('[\"stop_test_worker\"]' AS jsonb), :last_seen) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": worker_id, "last_seen": last_seen},
        )


def _job(
    db_engine,
    workflow_id: str,
    job_id: str,
    asset_id: str,
    *,
    status: str = "running",
    worker_id: str | None = "worker-stop",
    module_id: str = "worker",
) -> None:
    if worker_id is not None:
        _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, "
                "version, settings, created_at, started_at, pickup_deadline) VALUES (:job_id, :workflow_id, "
                ":module_id, :status, :worker_id, 1, :type_id, 1, '{}'::jsonb, :now, :started_at, :deadline)"
            ),
            {
                "job_id": job_id,
                "workflow_id": workflow_id,
                "module_id": module_id,
                "status": status,
                "worker_id": worker_id,
                "type_id": "stop_test_worker" if worker_id is not None else "wait",
                "now": _NOW,
                "started_at": _NOW if status in {"running", "cancelling"} else None,
                "deadline": _NOW + timedelta(seconds=30),
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
            {"job_id": job_id, "asset_id": asset_id},
        )


def _row(db_engine, query: str, **params) -> dict:
    with db_engine.connect() as connection:
        return dict(connection.execute(text(query), params).mappings().one())


# TESTS
def test_stop_cancels_open_assets_and_requests_running_worker_cancellation(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "running", attempts=7, wait_until=_NOW + timedelta(minutes=1))
    _asset(db_engine, workflow_id, "already-cancelling", attempts=2)
    _asset(db_engine, workflow_id, "waiting", step_status="waiting", attempts=3)
    _asset(db_engine, workflow_id, "pending", status="pending", module_id=None, step_status=None, attempts=2)
    _asset(db_engine, workflow_id, "held", status="on_hold", module_id=None, step_status=None, attempts=9)
    _asset(db_engine, workflow_id, "done", status="done", step_status=None, attempts=4)
    _asset(db_engine, workflow_id, "failed", status="failed", step_status=None, attempts=6)
    _job(db_engine, workflow_id, "job-running", "running")
    _job(db_engine, workflow_id, "job-cancelling", "already-cancelling", status="cancelling", worker_id="worker-pending-cancel")
    done_before = _row(db_engine, "SELECT status, current_module_id, step_status, attempts, updated_at FROM assets WHERE id = 'done'")
    failed_before = _row(db_engine, "SELECT status, current_module_id, step_status, attempts, updated_at FROM assets WHERE id = 'failed'")

    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, _NOW)

    job = _row(db_engine, "SELECT status, error FROM jobs WHERE id = 'job-running'")
    assert job == {"status": "cancelling", "error": "Workflow gestoppt"}
    assert _row(db_engine, "SELECT status, error FROM jobs WHERE id = 'job-cancelling'") == {"status": "cancelling", "error": None}
    for asset_id, previous_module in (("running", "worker"), ("waiting", "worker"), ("pending", None), ("held", None)):
        asset = _row(
            db_engine,
            "SELECT status, current_module_id, step_status, wait_until, from_module_id, from_output_id, attempts "
            "FROM assets WHERE id = :id",
            id=asset_id,
        )
        assert asset == {
            "status": "cancelled", "current_module_id": None, "step_status": None, "wait_until": None,
            "from_module_id": None, "from_output_id": None, "attempts": 0,
        }
        history = _row(
            db_engine,
            "SELECT kind, text, module_id FROM asset_history WHERE asset_id = :id ORDER BY id DESC LIMIT 1",
            id=asset_id,
        )
        assert history == {"kind": "info", "text": "Workflow gestoppt: Asset abgebrochen", "module_id": previous_module}
    assert _row(db_engine, "SELECT status, current_module_id, step_status, attempts, updated_at FROM assets WHERE id = 'done'") == done_before
    assert _row(db_engine, "SELECT status, current_module_id, step_status, attempts, updated_at FROM assets WHERE id = 'failed'") == failed_before
    workflow = _row(
        db_engine,
        "SELECT active, pausing, paused, schedule_waiting, run_started_at, counters_since, updated_at "
        "FROM workflows WHERE id = :id",
        id=workflow_id,
    )
    assert workflow == {
        "active": False, "pausing": False, "paused": False, "schedule_waiting": False,
        "run_started_at": None, "counters_since": _NOW, "updated_at": _NOW,
    }


@pytest.mark.parametrize(
    "outcome,result",
    [
        ("result", {"outcome": "result", "output": "success", "spawned": [{"path": "/data/new.mov", "output": "success"}]}),
        ("error", {"outcome": "error", "error": "late failure"}),
        ("cancelled", {"outcome": "cancelled"}),
        ("interrupted", {"outcome": "interrupted"}),
    ],
)
def test_late_worker_responses_for_cancelled_assets_are_discarded(db_engine, outcome, result):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "late-asset", attempts=5)
    _job(db_engine, workflow_id, "late-job", "late-asset")
    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, _NOW)
        assert apply_job_result(connection, "late-job", "worker-stop", result, _NOW + timedelta(seconds=1), 3)

    assert _row(db_engine, "SELECT status, attempts FROM assets WHERE id = 'late-asset'") == {"status": "cancelled", "attempts": 0}
    assert _row(db_engine, "SELECT outcome FROM job_assets WHERE job_id = 'late-job'") == {"outcome": "cancelled"}
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'late-job'") == {"status": "cancelled"}
    assert _row(db_engine, "SELECT count(*) AS count FROM assets WHERE workflow_id = :id", id=workflow_id)["count"] == 1
    assert _row(
        db_engine,
        "SELECT count(*) AS count FROM log_lines WHERE job_id = 'late-job' AND level = 'warn' "
        "AND text = 'Ergebnis nach Workflow-Stopp verworfen'",
    )["count"] == 1
    assert _row(
        db_engine,
        "SELECT count(*) AS count FROM log_lines WHERE job_id = 'late-job' AND text = 'Ergebnis: Abgebrochen'",
    )["count"] == 1


def test_stop_immediately_cancels_assigned_and_engine_wait_jobs(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "assigned-asset", attempts=1)
    _asset(db_engine, workflow_id, "wait-asset", module_id="wait", attempts=2, wait_until=_NOW + timedelta(minutes=1))
    _asset(db_engine, workflow_id, "worker-asset", attempts=3)
    _job(db_engine, workflow_id, "assigned-job", "assigned-asset", status="assigned", worker_id="worker-assigned")
    _job(db_engine, workflow_id, "wait-job", "wait-asset", status="running", worker_id=None, module_id="wait")
    _job(db_engine, workflow_id, "worker-job", "worker-asset", status="running", worker_id="worker-running")

    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, _NOW)

    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'assigned-job'") == {"status": "cancelled"}
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'wait-job'") == {"status": "cancelled"}
    assert _row(db_engine, "SELECT outcome FROM job_assets WHERE job_id = 'assigned-job'") == {"outcome": "cancelled"}
    assert _row(db_engine, "SELECT outcome FROM job_assets WHERE job_id = 'wait-job'") == {"outcome": "cancelled"}
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'worker-job'") == {"status": "cancelling"}
    assert _row(db_engine, "SELECT count(*) AS count FROM jobs WHERE workflow_id = :id AND status IN ('assigned', 'running', 'cancelling')", id=workflow_id)["count"] == 1


def test_stop_removes_unowned_and_cancelled_markers_but_keeps_purged_sources(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "watch-open", attempts=1)
    _asset(db_engine, workflow_id, "watch-done", status="done", step_status=None, attempts=1)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) VALUES (:id, 'watch', :now)"),
            {"id": workflow_id, "now": _NOW},
        )
        for path, asset_id, retention_purged in (
            ("/drop/no-asset", None, False),
            ("/drop/cancelled", "watch-open", False),
            ("/keep/done", "watch-done", False),
            ("/keep/purged", None, True),
        ):
            connection.execute(
                text(
                    "INSERT INTO watch_files "
                    "(workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id, retention_purged) "
                    "VALUES (:workflow_id, 'watch', :path, 1, 1, :now, :asset_id, :retention_purged)"
                ),
                {
                    "workflow_id": workflow_id,
                    "path": path,
                    "now": _NOW,
                    "asset_id": asset_id,
                    "retention_purged": retention_purged,
                },
            )
        assert stop_workflow(connection, workflow_id, _NOW)

    markers = _row(
        db_engine,
        "SELECT array_agg(path ORDER BY path) AS paths FROM watch_files WHERE workflow_id = :id",
        id=workflow_id,
    )["paths"]
    assert markers == ["/keep/done", "/keep/purged"]


@pytest.mark.parametrize("state", ["pausing", "paused"])
def test_stop_works_from_intermediate_and_paused_states(db_engine, state):
    workflow_id = _workflow(db_engine, active=False, **{state: True})
    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, _NOW)
    workflow = _row(db_engine, "SELECT active, pausing, paused, schedule_waiting, run_started_at, counters_since FROM workflows WHERE id = :id", id=workflow_id)
    assert workflow == {
        "active": False, "pausing": False, "paused": False, "schedule_waiting": False,
        "run_started_at": None, "counters_since": _NOW,
    }


def test_unknown_workflow_cannot_be_stopped(db_engine):
    with db_engine.begin() as connection:
        assert not stop_workflow(connection, "missing-workflow", _NOW)


def test_lost_worker_after_stop_finishes_job_without_retrying_cancelled_asset(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "lost-asset", attempts=8)
    _job(db_engine, workflow_id, "lost-job", "lost-asset", worker_id="worker-lost")
    stopped_at = _NOW + timedelta(seconds=1)
    lost_at = _NOW + timedelta(minutes=1)
    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, stopped_at)
        fail_lost_workers(connection, lost_at, EngineConfig(worker_timeout_s=1, max_attempts=3))

    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'lost-job'")["status"] not in {"assigned", "running", "cancelling"}
    assert _row(db_engine, "SELECT status, attempts FROM assets WHERE id = 'lost-asset'") == {"status": "cancelled", "attempts": 0}

@pytest.mark.parametrize("restarted", [False, True])
def test_late_result_does_not_take_reprocessed_asset(db_engine, restarted):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "reprocessed-asset", attempts=4)
    _job(db_engine, workflow_id, "old-job", "reprocessed-asset")
    result = {
        "outcome": "result",
        "output": "success",
        "spawned": [{"path": "/data/stale.mov", "output": "success"}],
    }

    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, _NOW)
        assert reprocess_assets(connection, ["reprocessed-asset"], None) == ["reprocessed-asset"]
    if restarted:
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow_id})
            connection.execute(
                text(
                    "UPDATE assets SET status = 'in_progress', current_module_id = 'worker', "
                    "step_status = 'running' WHERE id = 'reprocessed-asset'"
                )
            )
        _job(db_engine, workflow_id, "new-job", "reprocessed-asset")

    with db_engine.begin() as connection:
        assert apply_job_result(connection, "old-job", "worker-stop", result, _NOW + timedelta(seconds=1), 3)

    expected_asset = {
        "status": "in_progress" if restarted else "pending",
        "current_module_id": "worker" if restarted else None,
        "step_status": "running" if restarted else None,
        "attempts": 0,
    }
    assert _row(
        db_engine,
        "SELECT status, current_module_id, step_status, attempts FROM assets WHERE id = 'reprocessed-asset'",
    ) == expected_asset
    assert _row(db_engine, "SELECT outcome FROM job_assets WHERE job_id = 'old-job'") == {"outcome": "cancelled"}
    assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'old-job'") == {"status": "cancelled"}
    assert _row(db_engine, "SELECT count(*) AS count FROM assets WHERE workflow_id = :id", id=workflow_id)["count"] == 1
    if restarted:
        assert _row(db_engine, "SELECT status FROM jobs WHERE id = 'new-job'") == {"status": "running"}

