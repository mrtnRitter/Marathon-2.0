"""Tests for instant engine modules."""

# IMPORTS
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from engine_helpers import NOW, _connection, _module
from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.db.detail_queries import get_graph
from marathon.server.engine.tick import advance_assets


# FUNC

def _workflow(db_engine, *, error_connected=True, active=True):
    next_module = _module("next", "copy_file", "Weiter")
    modules = [_module("metadata", "set_metadata", "Metadaten setzen"), next_module]
    modules[0]["settings"] = {"entries": [{"key": "collection", "value": "{name}"}]}
    connections = [
        _connection("metadata", "success", "next"),
    ]
    if error_connected:
        connections.append(_connection("metadata", "error", "next"))
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Instant {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
        connection.execute(
            text("UPDATE workflows SET active = :active WHERE id = :id"),
            {"active": active, "id": workflow_id},
        )
    return workflow_id


def _asset(db_engine, workflow_id, *, asset_id="instant-asset", metadata=None):
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, "
        "metadata, list_position) VALUES (:id, :workflow_id, :name, 'pending', NULL, NULL, :metadata, 1)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(statement, {
            "id": asset_id,
            "workflow_id": workflow_id,
            "name": f"{asset_id}.mov",
            "metadata": metadata or {},
        })
    return asset_id


def _row(db_engine, query, **params):
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(query), params).mappings()]


# TESTS

def test_instant_module_applies_metadata_records_job_and_routes_success(db_engine):
    workflow_id = _workflow(db_engine)
    asset_id = _asset(db_engine, workflow_id, metadata={"path": "/media/source.mov"})

    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 2

    asset = _row(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]
    job = _row(db_engine, "SELECT * FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]
    job_asset = _row(db_engine, "SELECT * FROM job_assets WHERE job_id = :id", id=job["id"])[0]
    history = _row(
        db_engine,
        "SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id",
        id=asset_id,
    )

    assert asset["metadata"] == {"path": "/media/source.mov", "collection": "source"}
    assert (asset["current_module_id"], asset["step_status"]) == ("next", "waiting")
    assert (job["status"], job["worker_id"], job["type_id"], job["version"], job["progress"], job["output_id"]) == (
        "succeeded", None, "set_metadata", 2, 100, "success"
    )
    assert (job["started_at"], job["finished_at"], job_asset["outcome"], job_asset["output_id"]) == (
        NOW, NOW, "result", "success"
    )
    assert {"kind": "info", "text": "Metadatum „collection“: – → source"} in history
    with db_engine.connect() as connection:
        graph = get_graph(connection, workflow_id)
    assert next(module for module in graph["modules"] if module["id"] == "metadata")["counters"]["done"] == 1


def test_instant_module_pattern_error_routes_to_connected_error_output(db_engine):
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE workflow_modules SET settings = '{\"entries\":[{\"key\":\"label\",\"value\":\"{missing}\"}]}'::jsonb "
            "WHERE workflow_id = :id AND id = 'metadata'"
        ), {"id": workflow_id})
    asset_id = _asset(db_engine, workflow_id, metadata={"path": "/media/source.mov"})

    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 2

    asset = _row(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]
    job = _row(db_engine, "SELECT * FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]
    job_asset = _row(db_engine, "SELECT * FROM job_assets WHERE job_id = :id", id=job["id"])[0]
    history = _row(
        db_engine,
        "SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id",
        id=asset_id,
    )

    assert asset["metadata"] == {"path": "/media/source.mov"}
    assert (asset["current_module_id"], asset["step_status"]) == ("next", "waiting")
    assert (job["status"], job_asset["outcome"], job_asset["output_id"]) == ("succeeded", "error", None)
    assert {"kind": "error", "text": "Muster: Wert fehlt für „missing“"} in history


def test_instant_module_pattern_error_fails_when_error_is_unconnected(db_engine):
    workflow_id = _workflow(db_engine, error_connected=False)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE workflow_modules SET settings = '{\"entries\":[{\"key\":\"label\",\"value\":\"{missing}\"}]}'::jsonb "
            "WHERE workflow_id = :id AND id = 'metadata'"
        ), {"id": workflow_id})
    asset_id = _asset(db_engine, workflow_id, metadata={"path": "/media/source.mov"})

    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 2

    asset = _row(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]
    job = _row(db_engine, "SELECT * FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]
    job_asset = _row(db_engine, "SELECT * FROM job_assets WHERE job_id = :id", id=job["id"])[0]

    assert asset["status"] == "failed"
    assert asset["metadata"] == {"path": "/media/source.mov"}
    assert (job["status"], job_asset["outcome"]) == ("succeeded", "error")


def test_paused_workflow_does_not_run_instant_module(db_engine):
    workflow_id = _workflow(db_engine, active=False)
    asset_id = _asset(db_engine, workflow_id)

    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 0

    asset = _row(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]
    assert asset["status"] == "pending"
    assert _row(db_engine, "SELECT id FROM jobs WHERE workflow_id = :id", id=workflow_id) == []


def test_instant_module_exception_is_recorded_as_module_error(db_engine, monkeypatch):
    workflow_id = _workflow(db_engine, error_connected=False)
    asset_id = _asset(db_engine, workflow_id, metadata={"path": "/media/source.mov"})
    from marathon.modules import catalog_module

    module = catalog_module("set_metadata")
    assert module is not None

    def raise_error(job):
        raise RuntimeError("instant failure")

    monkeypatch.setattr(module, "run", raise_error)
    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 2

    asset = _row(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]
    job = _row(db_engine, "SELECT * FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]
    job_asset = _row(db_engine, "SELECT * FROM job_assets WHERE job_id = :id", id=job["id"])[0]
    history = _row(
        db_engine,
        "SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id",
        id=asset_id,
    )

    assert asset["status"] == "failed"
    assert asset["metadata"] == {"path": "/media/source.mov"}
    assert (job["status"], job_asset["outcome"], job_asset["error"]) == (
        "succeeded", "error", "instant failure"
    )
    assert {"kind": "error", "text": "instant failure"} in history


def test_instant_module_catalog_lookup_is_cached_per_tick(db_engine, monkeypatch):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, asset_id="instant-first")
    _asset(db_engine, workflow_id, asset_id="instant-second")
    from marathon.server.engine import tick

    catalog_calls = []
    original_catalog_module = tick.catalog_module

    def record_catalog_lookup(type_id):
        catalog_calls.append(type_id)
        return original_catalog_module(type_id)

    monkeypatch.setattr(tick, "catalog_module", record_catalog_lookup)
    with db_engine.begin() as connection:
        advance_assets(connection, NOW)

    assert catalog_calls == ["set_metadata"]
