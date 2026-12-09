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
from marathon.server.engine import jobs as job_ops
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

def _start_batch_job(db_engine, job_id: str) -> None:
    from marathon.server.engine import jobs as job_ops

    with db_engine.begin() as connection:
        assert job_ops.start_job(connection, job_id, "worker-1", NOW) is True

def _create_batch(db_engine, asset_ids: list[str], *, attempts: list[int] | None = None, module_id: str = "copy"):
    from marathon.server.engine import jobs as job_ops

    workflow_id = _workflow(db_engine)
    attempts = attempts or [0] * len(asset_ids)
    for index, (asset_id, attempt) in enumerate(zip(asset_ids, attempts, strict=True), start=1):
        _asset(db_engine, workflow_id, asset_id, current_module_id=module_id, attempts=attempt, list_position=index)
    _worker(db_engine)
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        job_id = job_ops.create_batch_job(connection, asset_ids, graph, "worker-1", NOW, 5)
    return workflow_id, job_id

# TESTS

def test_invalid_job_settings_fail_batch_assets_without_creating_job(db_engine, monkeypatch):
    workflow_id = _workflow(db_engine)
    asset_ids = ["invalid-settings-a", "invalid-settings-b"]
    for index, asset_id in enumerate(asset_ids, 1):
        _asset(db_engine, workflow_id, asset_id, list_position=index)
    _worker(db_engine)

    def fail_preparation(type_id, settings):
        raise ValueError("Profil beschädigt")

    monkeypatch.setattr(job_ops, "prepare_job_settings", fail_preparation)
    message = "Einstellungen für den Job ungültig: Profil beschädigt"
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        with pytest.raises(ValueError) as error:
            job_ops.create_batch_job(connection, asset_ids, graph, "worker-1", NOW, 5)
    assert str(error.value) == message

    with db_engine.connect() as connection:
        statuses = connection.execute(
            text("SELECT id, status FROM assets WHERE id IN (:a, :b) ORDER BY id"),
            {"a": asset_ids[0], "b": asset_ids[1]},
        ).all()
        job_count = connection.execute(
            text("SELECT count(*) FROM jobs WHERE workflow_id = :id"), {"id": workflow_id}
        ).scalar_one()
    assert statuses == [(asset_id, "failed") for asset_id in sorted(asset_ids)]
    assert job_count == 0
    assert all(_history(db_engine, asset_id)[-1]["text"] == message for asset_id in asset_ids)


def test_create_batch_job_three_assets_tracks_attempts_and_assignment_logs(db_engine):
    workflow_id, job_id = _create_batch(db_engine, ["batch-a", "batch-b", "batch-c"], attempts=[1, 4, 2])
    job = _job_row(db_engine, job_id)
    assert job["attempt"] == 5
    with db_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT asset_id FROM job_assets WHERE job_id = :job_id ORDER BY asset_id"), {"job_id": job_id}
        ).scalars().all()
        logs = connection.execute(
            text("SELECT asset_id, text FROM log_lines WHERE job_id = :job_id ORDER BY id"), {"job_id": job_id}
        ).mappings().all()
    assert rows == ["batch-a", "batch-b", "batch-c"]
    assert [(row["asset_id"], row["text"]) for row in logs] == [
        (asset_id, "Zugeteilt an GPU") for asset_id in rows
    ]
    assert _job_row(db_engine, job_id)["workflow_id"] == workflow_id

@pytest.mark.parametrize(
    ("outputs", "job_output"),
    [(["success", "success", "success"], "success"), (["success", None, "success"], None)],
)
def test_asset_results_track_progress_and_common_output(db_engine, outputs, job_output):
    from marathon.server.engine import jobs as job_ops

    _workflow_id, job_id = _create_batch(db_engine, ["result-a", "result-b", "result-c"])
    _start_batch_job(db_engine, job_id)
    for index, (asset_id, output) in enumerate(zip(["result-a", "result-b", "result-c"], outputs, strict=True)):
        with db_engine.begin() as connection:
            assert job_ops.apply_asset_result(
                connection, job_id, asset_id, "worker-1", {"outcome": "result", "output": output}, NOW, 3
            ) is True
        job = _job_row(db_engine, job_id)
        if index == 0:
            assert (job["status"], job["progress"]) == ("running", 33)
    job = _job_row(db_engine, job_id)
    assert (job["status"], job["progress"], job["output_id"]) == ("succeeded", 100, job_output)
    with db_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :job_id"), {"job_id": job_id}
        ).mappings().all()
    assert len(rows) == 3 and all(row["outcome"] == "result" and row["finished_at"] is not None for row in rows)

def test_mixed_asset_error_and_result_fails_job_with_first_error(db_engine):
    from marathon.server.engine import jobs as job_ops

    _workflow_id, job_id = _create_batch(db_engine, ["mixed-a", "mixed-b"])
    _start_batch_job(db_engine, job_id)
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(
            connection, job_id, "mixed-a", "worker-1", {"outcome": "error", "error": "Erster Fehler"}, NOW, 3
        ) is True
    assert _job_row(db_engine, job_id)["status"] == "running"
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(
            connection, job_id, "mixed-b", "worker-1", {"outcome": "result", "output": "success"}, NOW, 3
        ) is True
    job = _job_row(db_engine, job_id)
    assert (job["status"], job["error"]) == ("failed", "Erster Fehler")

def test_late_result_for_finished_asset_is_rejected_and_logged(db_engine):
    from marathon.server.engine import jobs as job_ops

    workflow_id, job_id = _create_batch(db_engine, ["late-a", "late-b"])
    _start_batch_job(db_engine, job_id)
    result = {"outcome": "result", "output": "success"}
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(connection, job_id, "late-a", "worker-1", result, NOW, 3) is True
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(connection, job_id, "late-a", "worker-1", result, NOW, 3) is False
    with db_engine.connect() as connection:
        log = connection.execute(
            text("SELECT asset_id, text FROM log_lines WHERE job_id = :job_id ORDER BY id DESC LIMIT 1"),
            {"job_id": job_id},
        ).mappings().one()
    assert (log["asset_id"], log["text"]) == ("late-a", "Spätes Ergebnis verworfen")
    assert _job_row(db_engine, job_id)["progress"] == 50
    assert _asset_row(db_engine, "late-a")["current_module_id"] == "move"
    assert workflow_id == _asset_row(db_engine, "late-a")["workflow_id"]

def test_asset_result_for_asset_outside_job_raises_job_not_found(db_engine):
    from marathon.server.engine import jobs as job_ops

    _workflow_id, job_id = _create_batch(db_engine, ["member-a"])
    with db_engine.begin() as connection, pytest.raises(JobNotFound):
        job_ops.apply_asset_result(
            connection, job_id, "not-a-member", "worker-1", {"outcome": "result", "output": "success"}, NOW, 3
        )

def test_cancelling_batch_finishes_and_returns_each_cancelled_asset(db_engine):
    from marathon.server.engine import jobs as job_ops

    _workflow_id, job_id = _create_batch(db_engine, ["cancel-a", "cancel-b"])
    _start_batch_job(db_engine, job_id)
    with db_engine.begin() as connection:
        job_ops.cancel_job(connection, job_id, "Workflow gestoppt", NOW)
    assert _job_row(db_engine, job_id)["status"] == "cancelling"
    for asset_id in ("cancel-a", "cancel-b"):
        with db_engine.begin() as connection:
            assert job_ops.apply_asset_result(
                connection, job_id, asset_id, "worker-1", {"outcome": "cancelled"}, NOW, 3
            ) is True
    job = _job_row(db_engine, job_id)
    assert job["status"] == "cancelled"
    with db_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :job_id"), {"job_id": job_id}
        ).mappings().all()
    assert len(rows) == 2 and all(row["outcome"] == "cancelled" and row["finished_at"] is not None for row in rows)
    assert all(_asset_row(db_engine, asset_id)["step_status"] == "waiting" for asset_id in ("cancel-a", "cancel-b"))

def test_interrupt_batch_only_affects_open_assets_and_rejects_late_results(db_engine):
    from marathon.server.engine import jobs as job_ops

    _workflow_id, job_id = _create_batch(db_engine, ["interrupt-a", "interrupt-b", "interrupt-c"])
    _start_batch_job(db_engine, job_id)
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(
            connection, job_id, "interrupt-a", "worker-1", {"outcome": "result", "output": "success"}, NOW, 3
        ) is True
    with db_engine.begin() as connection:
        job_ops.interrupt_job(connection, job_id, "Worker antwortet nicht", NOW, 3)
    assert _job_row(db_engine, job_id)["status"] == "interrupted"
    assert _asset_row(db_engine, "interrupt-a")["current_module_id"] == "move"
    assert _asset_row(db_engine, "interrupt-a")["attempts"] == 0
    with db_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT asset_id, outcome, finished_at FROM job_assets WHERE job_id = :job_id ORDER BY asset_id"),
            {"job_id": job_id},
        ).mappings().all()
    assert [(row["asset_id"], row["outcome"]) for row in rows] == [
        ("interrupt-a", "result"), ("interrupt-b", "interrupted"), ("interrupt-c", "interrupted")
    ]
    assert all(row["finished_at"] is not None for row in rows)
    with db_engine.begin() as connection:
        assert job_ops.apply_asset_result(
            connection, job_id, "interrupt-b", "worker-1", {"outcome": "result", "output": "success"}, NOW, 3
        ) is False
    assert _asset_row(db_engine, "interrupt-b")["current_module_id"] == "copy"

def test_drop_unstarted_batch_finishes_and_restores_all_assets(db_engine):
    from marathon.server.engine import jobs as job_ops

    _workflow_id, job_id = _create_batch(db_engine, ["drop-a", "drop-b"])
    with db_engine.begin() as connection:
        job_ops.drop_unstarted_job(connection, job_id, NOW)
    assert _job_row(db_engine, job_id)["status"] == "cancelled"
    with db_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT outcome, finished_at FROM job_assets WHERE job_id = :job_id"), {"job_id": job_id}
        ).mappings().all()
    assert len(rows) == 2 and all(row["outcome"] == "cancelled" and row["finished_at"] is not None for row in rows)
    assert all(_asset_row(db_engine, asset_id)["step_status"] == "waiting" for asset_id in ("drop-a", "drop-b"))
