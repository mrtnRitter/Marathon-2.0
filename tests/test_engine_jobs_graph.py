"""Tests for engine job lifecycle and worker results."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.flow import load_graph
from marathon.server.engine.jobs import (
    JobNotFound,
    JobWorkerMismatch,
    apply_job_result,
    cancel_job,
    create_job,
    drop_unstarted_job,
    graph_impact,
    interrupt_job,
    remove_missing_modules,
    request_pause,
    start_job,
)

from engine_helpers import NOW, _connection, _module

# FUNC

def _workflow(db_engine, modules: list[dict] | None = None, connections: list[dict] | None = None) -> str:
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
        workflow_id = create_workflow(connection, f"Job test {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
    return workflow_id

def _asset(
    db_engine,
    workflow_id: str,
    asset_id: str = "asset-1",
    *,
    status: str = "in_progress",
    current_module_id: str = "copy",
    step_status: str | None = "waiting",
    metadata: dict | None = None,
    from_module_id: str | None = "watch",
    from_output_id: str | None = "success",
    attempts: int = 0,
    wait_until: datetime | None = None,
    list_position: int = 1,
) -> None:
    statement = text(
        "INSERT INTO assets "
        "(id, workflow_id, name, status, current_module_id, step_status, metadata, from_module_id, "
        "from_output_id, attempts, wait_until, list_position) "
        "VALUES (:id, :workflow_id, :name, :status, :current_module_id, :step_status, :metadata, "
        ":from_module_id, :from_output_id, :attempts, :wait_until, :list_position)"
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
                "metadata": metadata or {},
                "from_module_id": from_module_id,
                "from_output_id": from_output_id,
                "attempts": attempts,
                "wait_until": wait_until,
                "list_position": list_position,
            },
        )

def _worker(db_engine, worker_id: str = "worker-1", name: str = "GPU") -> None:
    statement = text(
        "INSERT INTO workers (id, name, status, capabilities) "
        "VALUES (:id, :name, 'ready', :capabilities) ON CONFLICT (id) DO NOTHING"
    ).bindparams(bindparam("capabilities", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {"id": worker_id, "name": name, "capabilities": ["copy_file", "move_file"]},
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
    attempt: int = 1,
    error: str | None = None,
) -> None:
    _worker(db_engine, worker_id)
    statement = text(
        "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
        "settings, created_at, error) VALUES (:id, :workflow_id, :module_id, :status, :worker_id, "
        ":attempt, :type_id, 1, '{}'::jsonb, :created_at, :error)"
    )
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": job_id,
                "workflow_id": workflow_id,
                "module_id": module_id,
                "status": status,
                "worker_id": worker_id,
                "attempt": attempt,
                "type_id": "copy_file" if module_id == "copy" else "move_file",
                "created_at": NOW,
                "error": error,
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
            {"job_id": job_id, "asset_id": asset_id},
        )

def _row(db_engine, table: str, key: str, value: str) -> dict:
    with db_engine.connect() as connection:
        return dict(connection.execute(text(f"SELECT * FROM {table} WHERE {key} = :value"), {"value": value}).mappings().one())

def _asset_row(db_engine, asset_id: str = "asset-1") -> dict:
    return _row(db_engine, "assets", "id", asset_id)

def _job_row(db_engine, job_id: str = "job-1") -> dict:
    return _row(db_engine, "jobs", "id", job_id)

def _history(db_engine, asset_id: str = "asset-1") -> list[dict]:
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            text("SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id"), {"id": asset_id}
        ).mappings()]

def _logs(db_engine, workflow_id: str) -> list[dict]:
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            text("SELECT workflow_id, module_id, job_id, level, text FROM log_lines "
                 "WHERE workflow_id = :id ORDER BY id"), {"id": workflow_id}
        ).mappings()]

def _create_running_job(db_engine, *, status: str = "running", attempts: int = 0, asset_id: str = "asset-1"):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, asset_id, step_status="running", attempts=attempts)
    _job(db_engine, workflow_id, asset_id=asset_id, status=status, attempt=attempts + 1)
    return workflow_id

def _create_wait_job(db_engine, asset_id: str = "wait-asset"):
    from marathon.server.engine import jobs as job_ops

    workflow_id = _workflow(
        db_engine,
        modules=[_module("watch", "watchfolder"), _module("wait", "wait"), _module("move", "move_file")],
        connections=[_connection("watch", "success", "wait"), _connection("wait", "success", "move")],
    )
    _asset(db_engine, workflow_id, asset_id, current_module_id="wait")
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        job_id = job_ops.create_engine_job(connection, asset_id, graph, NOW)
    return workflow_id, job_id

# TESTS

def test_request_pause(db_engine):
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true, schedule_waiting = true, run_started_at = :now WHERE id = :id"), {"id": workflow_id, "now": NOW})
    _asset(db_engine, workflow_id, "assigned-asset")
    _job(db_engine, workflow_id, job_id="assigned-job", asset_id="assigned-asset", status="assigned")
    _asset(db_engine, workflow_id, "running-asset", list_position=2, step_status="running")
    _job(db_engine, workflow_id, job_id="running-job", asset_id="running-asset", status="running")
    _asset(db_engine, workflow_id, "waiting-asset", list_position=3, step_status="running", wait_until=NOW + timedelta(hours=1))
    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, NOW) is True
    state = _row(db_engine, "workflows", "id", workflow_id)
    assert (state["active"], state["schedule_waiting"], state["run_started_at"], state["pausing"], state["paused"]) == (False, True, NOW, True, False)
    assert state["updated_at"] == NOW
    assert _row(db_engine, "jobs", "id", "assigned-job")["status"] == "cancelled"
    assert _row(db_engine, "jobs", "id", "running-job")["status"] == "running"
    waiting = _row(db_engine, "assets", "id", "waiting-asset")
    assert (waiting["step_status"], waiting["wait_until"]) == ("running", NOW + timedelta(hours=1))

    finished_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE workflows SET active = true, schedule_waiting = true, run_started_at = :now WHERE id = :id"
        ), {"id": finished_id, "now": NOW})
        assert request_pause(connection, finished_id, NOW) is True
        paused = dict(connection.execute(
            text("SELECT * FROM workflows WHERE id=:id"), {"id": finished_id}
        ).mappings().one())
        assert (paused["active"], paused["schedule_waiting"], paused["run_started_at"], paused["pausing"], paused["paused"]) == (False, True, NOW, False, True)
        assert request_pause(connection, finished_id, NOW) is True
        after = dict(connection.execute(
            text("SELECT * FROM workflows WHERE id=:id"), {"id": finished_id}
        ).mappings().one())
        assert (after["active"], after["pausing"], after["updated_at"]) == (
            paused["active"], paused["pausing"], paused["updated_at"]
        )
        assert request_pause(connection, "missing", NOW) is False

def test_remove_missing_modules(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "waiting-asset")
    _asset(db_engine, workflow_id, "running-asset", list_position=2, step_status="running")
    _job(db_engine, workflow_id, job_id="running-job", asset_id="running-asset", status="running")
    with db_engine.begin() as connection:
        assert save_graph(connection, workflow_id, 2, [
            _module("watch", "watchfolder", "Watchfolder"), _module("move", "move_file", "Verschieben")
        ], [_connection("watch", "success", "move")]) == 3
        remove_missing_modules(connection, workflow_id, NOW)
    assert (_asset_row(db_engine, "waiting-asset")["current_module_id"], _asset_row(db_engine, "waiting-asset")["step_status"]) == (
        "move", "waiting"
    )
    assert _row(db_engine, "jobs", "id", "running-job")["status"] == "cancelling"

def test_result_of_removed_module_fails_asset(db_engine):
    workflow_id = _create_running_job(db_engine)
    with db_engine.begin() as connection:
        save_graph(connection, workflow_id, 2, [
            _module("watch", "watchfolder", "Watchfolder"), _module("move", "move_file", "Verschieben")
        ], [_connection("watch", "success", "move")])
        assert apply_job_result(connection, "job-1", "worker-1", {
            "outcome": "result", "output": "success", "log": []
        }, NOW, 3)
    assert _asset_row(db_engine)["status"] == "failed"
    assert _history(db_engine)[0] == {"kind": "error", "text": "Modul nicht mehr im Workflow"}

def test_graph_impact(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, current_module_id="copy")
    _job(db_engine, workflow_id, status="running")
    _asset(db_engine, workflow_id, "move-asset", current_module_id="move", list_position=2)

    with db_engine.begin() as connection:
        rerouted = graph_impact(connection, workflow_id, ["watch", "move"], [("watch", "success", "move")])
    assert rerouted["outcomes"] == {"rerouted": 1, "done": 0, "failed": 0}
    assert rerouted["assets"] == sum(rerouted["outcomes"].values()) == 1

    with db_engine.begin() as connection:
        completed = graph_impact(connection, workflow_id, ["watch", "move"], [])
    assert completed["outcomes"] == {"rerouted": 0, "done": 1, "failed": 0}

    with db_engine.begin() as connection:
        failed_source = graph_impact(connection, workflow_id, ["move"], [])
    assert failed_source["outcomes"] == {"rerouted": 0, "done": 0, "failed": 1}

    _asset(db_engine, workflow_id, "missing-source", current_module_id="copy", from_module_id=None, list_position=3)
    _asset(db_engine, workflow_id, "error-output", current_module_id="copy", from_output_id="error", list_position=4)
    with db_engine.begin() as connection:
        edge_cases = graph_impact(connection, workflow_id, ["watch", "move"], [("watch", "success", "move")])
    assert edge_cases["outcomes"] == {"rerouted": 1, "done": 0, "failed": 2}
    assert edge_cases["assets"] == sum(edge_cases["outcomes"].values()) == 3

def test_engine_wait_job_applies_result_and_asset_logs(db_engine):
    from marathon.server.engine import jobs as job_ops

    workflow_id, job_id = _create_wait_job(db_engine)
    with db_engine.connect() as connection:
        job = connection.execute(text("SELECT worker_id, status FROM jobs WHERE id = :id"), {"id": job_id}).mappings().one()
        start_log = connection.execute(
            text("SELECT asset_id, text FROM log_lines WHERE job_id = :id ORDER BY id"), {"id": job_id}
        ).mappings().one()
    assert (job["worker_id"], job["status"]) == (None, "running")
    assert (start_log["asset_id"], start_log["text"]) == ("wait-asset", "Wartezeit gestartet: 60 s")
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(
            connection,
            job_id,
            "wait-asset",
            None,
            {"outcome": "result", "output": "success", "log": ["Wartezeit abgelaufen"]},
            NOW + timedelta(seconds=60),
            3,
        ) is True
    assert _job_row(db_engine, job_id)["status"] == "succeeded"
    with db_engine.connect() as connection:
        logs = connection.execute(
            text("SELECT asset_id, text FROM log_lines WHERE job_id = :id ORDER BY id"), {"id": job_id}
        ).mappings().all()
        asset_job = connection.execute(
            text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :id"), {"id": job_id}
        ).mappings().one()
    assert [(row["asset_id"], row["text"]) for row in logs] == [
        ("wait-asset", "Wartezeit gestartet: 60 s"),
        ("wait-asset", "Wartezeit abgelaufen"),
        ("wait-asset", "Ergebnis: Erfolg"),
    ]
    assert asset_job["outcome"] == "result" and asset_job["finished_at"] is not None
    assert _asset_row(db_engine, "wait-asset")["current_module_id"] == "move"
    assert _asset_row(db_engine, "wait-asset")["workflow_id"] == workflow_id

@pytest.mark.parametrize("action", ["cancel", "pause"])
def test_engine_job_cancel_and_pause_are_immediate_and_clear_wait(db_engine, action):
    from marathon.server.engine import jobs as job_ops

    workflow_id, job_id = _create_wait_job(db_engine, f"wait-{action}")
    with db_engine.begin() as connection:
        if action == "cancel":
            job_ops.cancel_job(connection, job_id, "Workflow gestoppt", NOW)
        else:
            connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow_id})
            assert job_ops.request_pause(connection, workflow_id, NOW) is True
    asset = _asset_row(db_engine, f"wait-{action}")
    if action == "cancel":
        assert _job_row(db_engine, job_id)["status"] == "cancelled"
        with db_engine.connect() as connection:
            asset_job = connection.execute(
                text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :id"), {"id": job_id}
            ).mappings().one()
        assert asset_job["outcome"] == "cancelled" and asset_job["finished_at"] is not None
        assert asset["wait_until"] is None and asset["step_status"] == "waiting"
    else:
        assert _job_row(db_engine, job_id)["status"] == "running"
        with db_engine.connect() as connection:
            asset_job = connection.execute(
                text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :id"), {"id": job_id}
            ).mappings().one()
        assert asset_job["outcome"] is None and asset_job["finished_at"] is None
        assert asset["wait_until"] == NOW + timedelta(seconds=60) and asset["step_status"] == "running"
        assert _row(db_engine, "workflows", "id", workflow_id)["pausing"] is True

def test_engine_job_removed_module_is_completed_once(db_engine):
    from marathon.server.engine import jobs as job_ops

    workflow_id, job_id = _create_wait_job(db_engine, "wait-removed")
    with db_engine.begin() as connection:
        save_graph(
            connection,
            workflow_id,
            2,
            [_module("watch", "watchfolder"), _module("move", "move_file")],
            [_connection("watch", "success", "move")],
        )
        job_ops.remove_missing_modules(connection, workflow_id, NOW)
    assert _job_row(db_engine, job_id)["status"] == "cancelled"
    with db_engine.connect() as connection:
        asset_job = connection.execute(
            text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :id"), {"id": job_id}
        ).mappings().one()
    assert asset_job["outcome"] == "cancelled" and asset_job["finished_at"] is not None
    assert _asset_row(db_engine, "wait-removed")["wait_until"] is None
