"""Tests for sticky worker locality in engine job assignment and results."""

# IMPORTS
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from engine_helpers import NOW, _connection, _module
from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.jobs import apply_job_result
from marathon.server.engine.tick import assign_jobs


# FUNC
def _workflow(db_engine, settings: dict | None = None) -> str:
    copy_module = _module("copy", "copy_file", "Kopieren")
    copy_module["settings"] = settings or {}
    modules = [_module("watch", "watchfolder", "Watchfolder"), copy_module]
    connections = [_connection("watch", "success", "copy")]
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Locality {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
        connection.execute(
            text("UPDATE workflows SET active = true, schedule_waiting = false WHERE id = :id"),
            {"id": workflow_id},
        )
    return workflow_id


def _asset(
    db_engine,
    workflow_id: str,
    asset_id: str,
    *,
    locality_worker_id: str | None = None,
    list_position: int = 1,
    step_status: str = "waiting",
) -> None:
    statement = text(
        "INSERT INTO assets "
        "(id, workflow_id, name, status, current_module_id, step_status, metadata, list_position, locality_worker_id) "
        "VALUES (:id, :workflow_id, :name, 'in_progress', 'copy', :step_status, :metadata, :list_position, :worker_id)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": asset_id,
                "workflow_id": workflow_id,
                "name": f"{asset_id}.mov",
                "step_status": step_status,
                "metadata": {"path": f"D:\\media\\{asset_id}.mov"},
                "list_position": list_position,
                "worker_id": locality_worker_id,
            },
        )


def _worker(
    db_engine,
    worker_id: str,
    *,
    name: str | None = None,
    status: str = "ready",
    skills: list[str] | None = None,
) -> None:
    skills = ["copy_file"] if skills is None else skills
    statement = text(
        "INSERT INTO workers (id, name, status, online, approved, client_available, skills, capabilities) "
        "VALUES (:id, :name, :status, true, true, true, :skills, :capabilities)"
    ).bindparams(bindparam("skills", type_=JSONB), bindparam("capabilities", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": worker_id,
                "name": name or worker_id,
                "status": status,
                "skills": skills,
                "capabilities": ["copy_file"],
            },
        )


def _assign(db_engine) -> int:
    with db_engine.begin() as connection:
        return assign_jobs(connection, NOW, EngineConfig())


def _rows(db_engine, query: str, **params) -> list[dict]:
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(query), params).mappings()]


def _asset_row(db_engine, asset_id: str) -> dict:
    return _rows(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]


def _path_ref(worker_id: str, path: str) -> dict:
    return {"location": "local", "worker_id": worker_id, "path": path}


def _apply_result(db_engine, workflow_id: str, asset_id: str, result: dict) -> None:
    _worker(db_engine, "worker-1")
    _asset(db_engine, workflow_id, asset_id, locality_worker_id="worker-1")
    assert _assign(db_engine) == 1
    job = _rows(db_engine, "SELECT id, worker_id FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE jobs SET status = 'running', started_at = :now WHERE id = :id"),
            {"id": job["id"], "now": NOW},
        )
        apply_job_result(connection, job["id"], job["worker_id"], result, NOW, 3)


# TESTS
def test_asset_locality_overrides_worker_rank(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "asset-a", locality_worker_id="worker-a")
    _worker(db_engine, "worker-a", name="Rechner A", skills=["other", "copy_file"])
    _worker(db_engine, "worker-b", name="Rechner B", skills=["copy_file"])

    assert _assign(db_engine) == 1
    jobs = _rows(db_engine, "SELECT worker_id FROM jobs WHERE workflow_id = :id", id=workflow_id)
    assert jobs == [{"worker_id": "worker-a"}]


def test_unavailable_local_worker_does_not_block_unbound_asset(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "bound", locality_worker_id="worker-a", list_position=1)
    _asset(db_engine, workflow_id, "unbound", list_position=2)
    _worker(db_engine, "worker-a", status="stopped")
    _worker(db_engine, "worker-b")

    assert _assign(db_engine) == 1
    assert _asset_row(db_engine, "bound")["step_status"] == "waiting"
    jobs = _rows(db_engine, "SELECT ja.asset_id, j.worker_id FROM jobs AS j JOIN job_assets AS ja ON ja.job_id = j.id")
    assert jobs == [{"asset_id": "unbound", "worker_id": "worker-b"}]


def test_deleted_asset_worker_fails_asset(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "asset-a", locality_worker_id="missing-worker")

    assert _assign(db_engine) == 1
    assert _asset_row(db_engine, "asset-a")["status"] == "failed"
    history = _rows(db_engine, "SELECT kind, text FROM asset_history WHERE asset_id = :id", id="asset-a")
    assert history[0]["text"] == "Worker oder Pfad existiert nicht mehr"


def test_asset_and_module_workers_must_match(db_engine):
    workflow_id = _workflow(db_engine, {"target": _path_ref("worker-b", "D:\\target")})
    _asset(db_engine, workflow_id, "asset-a", locality_worker_id="worker-a")
    _worker(db_engine, "worker-a", name="Rechner A")
    _worker(db_engine, "worker-b", name="Rechner B")

    assert _assign(db_engine) == 1
    assert _asset_row(db_engine, "asset-a")["status"] == "failed"
    history = _rows(db_engine, "SELECT text FROM asset_history WHERE asset_id = :id", id="asset-a")
    assert history[0]["text"] == "Asset liegt auf Rechner A, Modul arbeitet auf Rechner B"


def test_local_module_target_limits_unbound_asset_to_target_worker(db_engine):
    workflow_id = _workflow(db_engine, {"target": _path_ref("worker-b", "D:\\target")})
    _asset(db_engine, workflow_id, "asset-a")
    _worker(db_engine, "worker-a", skills=["copy_file"])
    _worker(db_engine, "worker-b", skills=["other", "copy_file"])

    assert _assign(db_engine) == 1
    jobs = _rows(db_engine, "SELECT worker_id FROM jobs WHERE workflow_id = :id", id=workflow_id)
    assert jobs == [{"worker_id": "worker-b"}]


def test_parallel_batches_never_mix_locality_targets(db_engine):
    workflow_id = _workflow(db_engine, {"parallel": 3})
    _asset(db_engine, workflow_id, "asset-a", locality_worker_id="worker-a", list_position=1)
    _asset(db_engine, workflow_id, "asset-b", locality_worker_id="worker-b", list_position=2)
    _asset(db_engine, workflow_id, "unbound", list_position=3)
    _worker(db_engine, "worker-a", skills=["other", "other-2", "copy_file"])
    _worker(db_engine, "worker-b", skills=["other", "copy_file"])
    _worker(db_engine, "worker-c", skills=["copy_file"])

    assert _assign(db_engine) == 3
    jobs = _rows(
        db_engine,
        "SELECT j.worker_id, array_agg(ja.asset_id ORDER BY ja.asset_id) AS asset_ids "
        "FROM jobs AS j JOIN job_assets AS ja ON ja.job_id = j.id GROUP BY j.worker_id ORDER BY j.worker_id",
    )
    assert jobs == [
        {"worker_id": "worker-a", "asset_ids": ["asset-a"]},
        {"worker_id": "worker-b", "asset_ids": ["asset-b"]},
        {"worker_id": "worker-c", "asset_ids": ["unbound"]},
    ]


@pytest.mark.parametrize(
    ("path", "expected_worker"),
    [(r"\\server\share\out.mov", None), (r"D:\out.mov", "worker-1")],
)
def test_result_asset_path_updates_locality(db_engine, path: str, expected_worker: str | None):
    workflow_id = _workflow(db_engine)
    _apply_result(
        db_engine,
        workflow_id,
        "asset-a",
        {"outcome": "result", "output": "success", "asset_path": path, "log": []},
    )

    asset = _asset_row(db_engine, "asset-a")
    assert asset["metadata"]["path"] == path
    assert asset["locality_worker_id"] == expected_worker


def test_spawned_network_asset_is_unbound_and_original_locality_is_preserved(db_engine):
    workflow_id = _workflow(db_engine)
    _worker(db_engine, "worker-1")
    _asset(db_engine, workflow_id, "asset-a", locality_worker_id="worker-1")
    assert _assign(db_engine) == 1
    job = _rows(db_engine, "SELECT id, worker_id FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]

    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE jobs SET status = 'running', started_at = :now WHERE id = :id"),
            {"id": job["id"], "now": NOW},
        )
        apply_job_result(
            connection,
            job["id"],
            job["worker_id"],
            {
                "outcome": "result",
                "output": "original",
                "spawned": [{"path": r"\\server\share\copy.mov", "output": "success", "log": []}],
                "log": [],
            },
            NOW,
            3,
        )

    original = _asset_row(db_engine, "asset-a")
    spawned = _rows(
        db_engine,
        "SELECT locality_worker_id, metadata FROM assets WHERE workflow_id = :id AND id <> 'asset-a'",
        id=workflow_id,
    )[0]
    assert original["locality_worker_id"] == "worker-1"
    assert spawned["metadata"]["path"] == r"\\server\share\copy.mov"
    assert spawned["locality_worker_id"] is None
