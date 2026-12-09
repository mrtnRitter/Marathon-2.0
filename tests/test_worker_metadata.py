from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.engine.protocol import poll_commands
from api_worker_helpers import _batch_job
from worker_runtime_helpers import WorkerTestServer, job, stop_runtime, wait_until
from worker_module_host_helpers import start_runtime


@pytest.fixture
def server() -> Iterator[WorkerTestServer]:
    instance = WorkerTestServer()
    try:
        yield instance
    finally:
        instance.close()


def test_offered_metadata_reaches_module_and_result(server: WorkerTestServer, tmp_path: Path) -> None:
    metadata = {"camera": "A", "width": 1920}
    capture_path = tmp_path / "module-metadata.json"
    prepared_settings = {
        "capture_metadata_file": str(capture_path),
        "output": "success",
        "result_metadata": {"rendition": "proxy"},
        "spawned": [{"path": "/proxy.mov", "output": "success", "metadata": {"kind": "proxy"}}],
    }
    server.routes["poll"] = lambda _: (
        200, {"jobs": [job() | {"settings": prepared_settings, "assets": [{"id": "a1", "path": "/x", "metadata": metadata}]}], "cancel": []}
    ) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert json.loads(capture_path.read_text(encoding="utf-8")) == metadata
        assert payload["metadata"] == {"rendition": "proxy"}
        assert payload["spawned"] == [{
            "path": "/proxy.mov", "output": "success", "log": [], "metadata": {"kind": "proxy"},
        }]
    finally:
        stop_runtime(stop, thread)


def test_missing_metadata_defaults_to_empty_and_is_omitted(server: WorkerTestServer, tmp_path: Path) -> None:
    capture_path = tmp_path / "module-metadata.json"
    prepared_settings = {
        "capture_metadata_file": str(capture_path),
        "output": "success",
        "spawned": [{"path": "/copy", "output": "success"}],
    }
    server.routes["poll"] = lambda _: (200, {"jobs": [job() | {"settings": prepared_settings}], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert json.loads(capture_path.read_text(encoding="utf-8")) == {}
        assert "metadata" not in payload
        assert "metadata" not in payload["spawned"][0]
    finally:
        stop_runtime(stop, thread)


def test_retryable_error_is_reported_for_another_attempt(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job() | {"settings": {"test_mode": "retry"}}], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        assert server.matching("/result")[0]["payload"] == {
            "worker_id": "w", "outcome": "error", "error": "RetryableError", "retry": True,
        }
    finally:
        stop_runtime(stop, thread)


def test_poll_commands_includes_asset_metadata(db_engine: Any) -> None:
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
    _, _, asset_ids = _batch_job(db_engine, status="assigned")
    stored_metadata = {asset_ids[0]: {"path": "/media/a.mov", "collection": "release"}, asset_ids[1]: {}}
    statement = text("UPDATE assets SET metadata = :metadata WHERE id = :asset_id").bindparams(
        bindparam("metadata", type_=JSONB)
    )
    with db_engine.begin() as connection:
        for asset_id, metadata in stored_metadata.items():
            connection.execute(statement, {"asset_id": asset_id, "metadata": metadata})
        response = poll_commands(connection, "worker-1", [], 0)

    offered_assets = response["jobs"][0]["assets"]
    assert {asset["id"]: asset["metadata"] for asset in offered_assets} == stored_metadata
