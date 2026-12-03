"""Integration tests for the worker protocol API."""

import asyncio
from datetime import datetime, timedelta, timezone
import os
import stat
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.common.availability import default_availability
from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.flow import load_graph
from marathon.server.engine.jobs import create_batch_job, create_job, start_job
from marathon.server.app import create_app
from marathon.server.worker_auth import hash_token


now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _default_availability():
    return default_availability()


def _headers(worker_id="worker-1"):
    return {"Authorization": f"Bearer worker-token-{worker_id}"}


headers = _headers()
server_headers = {"Authorization": "Bearer test-token"}


@pytest.fixture
def api_client(db_engine, tmp_path):
    """Provide a token-protected app backed by the test database."""
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(
        static_dir=static_dir,
        engine=db_engine,
        worker_token="test-token",
        engine_config=EngineConfig(poll_timeout_s=1),
    )
    with TestClient(app) as client:
        yield client


def _worker(db_engine, worker_id="worker-1", *, status="ready", name="Worker", skills=None, last_seen=None, approved=True):
    statement = text(
        "INSERT INTO workers (id, name, status, capabilities, skills, client_version, ip_address, last_seen, created_at, token_hash, approved) "
        "VALUES (:id, :name, :status, :capabilities, :skills, '', NULL, :last_seen, :created_at, :token_hash, :approved) "
        "ON CONFLICT (id) DO NOTHING"
    ).bindparams(
        bindparam("capabilities", type_=JSONB), bindparam("skills", type_=JSONB),
    )
    with db_engine.begin() as connection:
        connection.execute(statement, {
            "id": worker_id, "name": name, "status": status, "capabilities": ["copy_file", "move_file"],
            "skills": skills if skills is not None else ["copy_file", "move_file"],
            "last_seen": last_seen, "created_at": now, "token_hash": hash_token(f"worker-token-{worker_id}"),
            "approved": approved,
        })


def _workflow(db_engine):
    suffix = uuid4().hex[:8]
    modules = [
        {"id": "watch", "type_id": "watchfolder", "name": "Watch", "description": "",
         "position": {"x": 0, "y": 0}, "settings": {}, "locked": False},
        {"id": "copy", "type_id": "copy_file", "name": "Copy", "description": "",
         "position": {"x": 200, "y": 0}, "settings": {}, "locked": False},
        {"id": "move", "type_id": "move_file", "name": "Move", "description": "",
         "position": {"x": 400, "y": 0}, "settings": {}, "locked": False},
    ]
    connections = [
        {"source_module_id": "watch", "source_output_id": "success", "target_module_id": "copy"},
        {"source_module_id": "copy", "source_output_id": "success", "target_module_id": "move"},
    ]
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, f"Worker API {suffix}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
    return workflow_id


def _job(db_engine, worker_id="worker-1", *, status="assigned", asset_id=None):
    _worker(db_engine, worker_id)
    workflow_id = _workflow(db_engine)
    asset_id = asset_id or f"asset-{uuid4().hex[:10]}"
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, metadata, "
        "list_position, attempts, created_at, updated_at) VALUES (:id, :workflow_id, :name, 'in_progress', "
        "'copy', 'waiting', :metadata, 1, 0, :created_at, :updated_at)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(statement, {
            "id": asset_id, "workflow_id": workflow_id, "name": f"{asset_id}.mov",
            "metadata": {"path": f"/media/{asset_id}.mov"}, "created_at": now, "updated_at": now,
        })
        graph = load_graph(connection, workflow_id)
        job_id = create_job(connection, asset_id, graph, worker_id, now, 60)
        if status in ("running", "cancelling"):
            assert start_job(connection, job_id, worker_id, now)
        if status == "cancelling":
            connection.execute(text("UPDATE jobs SET status = 'cancelling' WHERE id = :id"), {"id": job_id})
    return job_id, workflow_id, asset_id


def _batch_job(db_engine, worker_id="worker-1", *, status="running"):
    _worker(db_engine, worker_id)
    workflow_id = _workflow(db_engine)
    asset_ids = [f"asset-{uuid4().hex[:10]}" for _ in range(2)]
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, metadata, "
        "list_position, attempts, created_at, updated_at) VALUES (:id, :workflow_id, :name, 'in_progress', "
        "'copy', 'waiting', :metadata, :list_position, 0, :created_at, :updated_at)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        for index, asset_id in enumerate(asset_ids, start=1):
            connection.execute(statement, {
                "id": asset_id, "workflow_id": workflow_id, "name": f"{asset_id}.mov",
                "metadata": {"path": f"/media/{asset_id}.mov"}, "list_position": index,
                "created_at": now, "updated_at": now,
            })
        graph = load_graph(connection, workflow_id)
        job_id = create_batch_job(connection, asset_ids, graph, worker_id, now, 60)
        if status == "running":
            assert start_job(connection, job_id, worker_id, now)
    return job_id, workflow_id, asset_ids


def _row(db_engine, table, key, value):
    with db_engine.connect() as connection:
        row = connection.execute(text(f"SELECT * FROM {table} WHERE {key} = :value"), {"value": value}).mappings().one()
    return dict(row)
