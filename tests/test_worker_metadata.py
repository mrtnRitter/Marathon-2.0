from __future__ import annotations

from typing import Any, Iterator

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import _job as job_contract, load_catalog
from marathon.modules._job import ModuleResult, SpawnedAsset
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.engine.protocol import poll_commands
from api_worker_helpers import _batch_job
from worker_runtime_helpers import WorkerTestServer, job, start_runtime, stop_runtime, wait_until


@pytest.fixture
def server() -> Iterator[WorkerTestServer]:
    instance = WorkerTestServer()
    try:
        yield instance
    finally:
        instance.close()


def test_offered_metadata_reaches_module_and_result(server: WorkerTestServer) -> None:
    metadata = {"camera": "A", "width": 1920}
    server.routes["poll"] = lambda _: (
        200, {"jobs": [job() | {"assets": [{"id": "a1", "path": "/x", "metadata": metadata}]}], "cancel": []}
    ) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    seen: list[dict[str, Any]] = []

    def run_module(module_job: Any) -> ModuleResult:
        seen.append(dict(module_job.metadata))
        return ModuleResult(
            "success",
            metadata={"rendition": "proxy"},
            spawned=(SpawnedAsset("/proxy.mov", "success", metadata={"kind": "proxy"}),),
        )

    stop, thread, _ = start_runtime(server, run_module)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert seen == [metadata]
        assert payload["metadata"] == {"rendition": "proxy"}
        assert payload["spawned"] == [{
            "path": "/proxy.mov", "output": "success", "log": [], "metadata": {"kind": "proxy"},
        }]
    finally:
        stop_runtime(stop, thread)


def test_missing_metadata_defaults_to_empty_and_is_omitted(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    seen: list[dict[str, Any]] = []

    def run_module(module_job: Any) -> ModuleResult:
        seen.append(dict(module_job.metadata))
        return ModuleResult("success", spawned=(SpawnedAsset("/copy", "success"),))

    stop, thread, _ = start_runtime(server, run_module)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert seen == [{}]
        assert "metadata" not in payload
        assert "metadata" not in payload["spawned"][0]
    finally:
        stop_runtime(stop, thread)


def test_retryable_error_is_reported_for_another_attempt(server: WorkerTestServer) -> None:
    retryable_error = getattr(job_contract, "RetryableError", None)
    assert retryable_error is not None
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})

    def run_module(_: Any) -> None:
        raise retryable_error()

    stop, thread, _ = start_runtime(server, run_module)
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
