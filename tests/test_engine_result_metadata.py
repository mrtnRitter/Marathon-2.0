"""Contract tests for worker-result metadata and retries."""

# IMPORTS
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from api_worker_helpers import _job as _api_job, _row, api_client, headers
from engine_helpers import NOW, _module
from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.flow import load_graph, route_asset
from marathon.server.engine.jobs import apply_job_result


# FUNC

def _workflow(db_engine, *, module_id="copy", type_id="copy_file", connections=None, modules=None):
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Result metadata {uuid4().hex[:8]}", "")
        save_graph(
            connection,
            workflow_id,
            1,
            modules or [_module(module_id, type_id, "Transcode")],
            connections or [],
        )
    return workflow_id


def _asset(db_engine, workflow_id, *, asset_id="asset-source", metadata=None, attempts=0):
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, "
        "metadata, attempts, list_position) VALUES (:id, :workflow_id, :name, 'in_progress', "
        "'copy', 'running', :metadata, :attempts, 1)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(statement, {
            "id": asset_id,
            "workflow_id": workflow_id,
            "name": f"{asset_id}.mov",
            "metadata": metadata or {},
            "attempts": attempts,
        })
    return asset_id


def _worker(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO workers (id, name, status, capabilities) "
            "VALUES ('worker-1', 'GPU', 'ready', '[\"copy_file\"]'::jsonb) "
            "ON CONFLICT (id) DO NOTHING"
        ))


def _job(db_engine, workflow_id, asset_id="asset-source", job_id="job-result"):
    _worker(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
            "settings, created_at) VALUES (:id, :workflow_id, 'copy', 'running', 'worker-1', 1, "
            "'copy_file', 1, '{}'::jsonb, :now)"
        ), {"id": job_id, "workflow_id": workflow_id, "now": NOW})
        connection.execute(text(
            "INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"
        ), {"job_id": job_id, "asset_id": asset_id})
    return job_id


def _row_by_id(db_engine, table, key, value):
    with db_engine.connect() as connection:
        return dict(connection.execute(
            text(f"SELECT * FROM {table} WHERE {key} = :value"), {"value": value}
        ).mappings().one())


def _histories(db_engine, asset_id):
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            text("SELECT kind, text FROM asset_history WHERE asset_id = :asset_id ORDER BY id"),
            {"asset_id": asset_id},
        ).mappings()]


def _apply(db_engine, job_id, asset_id, result, *, max_attempts=3):
    with db_engine.begin() as connection:
        return apply_job_result(connection, job_id, "worker-1", result, NOW, max_attempts)


# TESTS

def test_metadata_set_remove_and_history_only_for_changes(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={"remove": "old", "unchanged": "keep", "enabled": 0})
    _job(db_engine, workflow_id)

    _apply(db_engine, "job-result", "asset-source", {
        "outcome": "result",
        "output": None,
        "asset_path": "/updated.mov",
        "metadata": {"set": "new", "remove": None, "unchanged": "keep", "enabled": False},
    })

    assert _row_by_id(db_engine, "assets", "id", "asset-source")["metadata"] == {
        "set": "new", "unchanged": "keep", "enabled": False, "path": "/updated.mov"
    }
    metadata_history = [
        item for item in _histories(db_engine, "asset-source")
        if item["text"].startswith("Metadatum „")
    ]
    assert metadata_history == [
        {"kind": "info", "text": "Metadatum „set“: – → new"},
        {"kind": "info", "text": "Metadatum „remove“: old → –"},
        {"kind": "info", "text": "Metadatum „enabled“: 0 → False"},
    ]


@pytest.mark.parametrize(("target", "metadata", "error"), [
    ("result", {"Bad-Key": 1}, "Ungültiger Metadaten-Schlüssel: Bad-Key"),
    ("result", {"path": "/forbidden.mov"}, "Metadatum nicht erlaubt: path"),
    ("result", {"source_path": "/forbidden.mov"}, "Metadatum nicht erlaubt: source_path"),
    ("result", {"items": [1]}, "Ungültiger Metadaten-Wert: items"),
    ("spawned", {"bad key": "x"}, "Ungültiger Metadaten-Schlüssel: bad key"),
    ("spawned", {"source_path": "/forbidden.mov"}, "Metadatum nicht erlaubt: source_path"),
    ("spawned", {"rendition": ["proxy"]}, "Ungültiger Metadaten-Wert: rendition"),
])
def test_invalid_metadata_fails_without_applying_result(db_engine, target, metadata, error):
    workflow_id = _workflow(db_engine)
    original = {"path": "/original.mov", "keep": True}
    _asset(db_engine, workflow_id, metadata=original)
    _job(db_engine, workflow_id)
    result = {
        "outcome": "result",
        "output": "success",
        "log": ["must not be written"],
        "asset_path": "/changed.mov",
        "metadata": metadata if target == "result" else {},
        "spawned": [{"path": "/proxy.mov", "output": "success", "metadata": metadata}]
        if target == "spawned" else [{"path": "/proxy.mov", "output": "success"}],
    }

    _apply(db_engine, "job-result", "asset-source", result)

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["status"] == "failed"
    assert asset["metadata"] == original
    assert {"kind": "error", "text": error} in _histories(db_engine, "asset-source")
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT count(*) FROM assets WHERE workflow_id = :workflow_id"
        ), {"workflow_id": workflow_id}).scalar_one() == 1
        assert connection.execute(text(
            "SELECT count(*) FROM log_lines WHERE workflow_id = :workflow_id AND text = 'must not be written'"
        ), {"workflow_id": workflow_id}).scalar_one() == 0


def test_spawned_asset_inherits_metadata_and_records_origin(db_engine):
    workflow_id = _workflow(
        db_engine,
        modules=[_module("copy", "copy_file", "Transcode"), _module("next", "move_file", "Move")],
        connections=[{"source_module_id": "copy", "source_output_id": "success", "target_module_id": "next"}],
    )
    source_metadata = {"path": "/source.mov", "source_path": "/original.mov", "camera": "A", "old": "value"}
    _asset(db_engine, workflow_id, metadata=source_metadata)
    _job(db_engine, workflow_id)

    _apply(db_engine, "job-result", "asset-source", {
        "outcome": "result",
        "output": None,
        "spawned": [{
            "path": "/render/proxy.mov",
            "output": "success",
            "metadata": {"camera": "B", "rendition": "proxy", "old": None},
        }],
    })

    with db_engine.connect() as connection:
        spawned = dict(connection.execute(text(
            "SELECT * FROM assets WHERE workflow_id = :workflow_id AND id <> 'asset-source'"
        ), {"workflow_id": workflow_id}).mappings().one())
    assert spawned["metadata"] == {"camera": "B", "rendition": "proxy", "path": "/render/proxy.mov"}
    assert spawned["parent_asset_id"] == "asset-source"
    assert spawned["origin_module_id"] == "copy"
    assert spawned["origin_output_id"] == "success"


def test_retryable_errors_wait_at_same_module_until_attempt_limit(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine)

    for attempt in (1, 2):
        job_id = f"job-retry-{attempt}"
        if attempt == 1:
            _job(db_engine, workflow_id, job_id=job_id)
        else:
            with db_engine.begin() as connection:
                connection.execute(text(
                    "UPDATE assets SET step_status = 'running' WHERE id = 'asset-source'"
                ))
                connection.execute(text(
                    "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, settings, created_at) "
                    "VALUES (:id, :workflow_id, 'copy', 'running', 'worker-1', :attempt, 'copy_file', 1, '{}'::jsonb, :now)"
                ), {"id": job_id, "workflow_id": workflow_id, "attempt": attempt, "now": NOW})
                connection.execute(text(
                    "INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, 'asset-source')"
                ), {"job_id": job_id})

        _apply(db_engine, job_id, "asset-source", {
            "outcome": "error", "error": "Encoder crash", "retry": True,
        })
        asset = _row_by_id(db_engine, "assets", "id", "asset-source")
        job_asset = _row_by_id(db_engine, "job_assets", "job_id", job_id)
        assert (asset["status"], asset["current_module_id"], asset["step_status"], asset["attempts"]) == (
            "in_progress", "copy", "waiting", attempt
        )
        assert job_asset["outcome"] == "error"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE assets SET step_status = 'running' WHERE id = 'asset-source'"))
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, settings, created_at) "
            "VALUES ('job-retry-3', :workflow_id, 'copy', 'running', 'worker-1', 3, 'copy_file', 1, '{}'::jsonb, :now)"
        ), {"workflow_id": workflow_id, "now": NOW})
        connection.execute(text(
            "INSERT INTO job_assets (job_id, asset_id) VALUES ('job-retry-3', 'asset-source')"
        ))

    _apply(db_engine, "job-retry-3", "asset-source", {
        "outcome": "error", "error": "Encoder crash", "retry": True,
    })

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["status"] == "failed"
    assert _row_by_id(db_engine, "jobs", "id", "job-retry-3")["error"] == (
        "Nach 3 Versuchen fehlgeschlagen: Encoder crash"
    )
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT count(*) FROM log_lines WHERE workflow_id = :workflow_id AND level = 'warn' AND text = :message"
        ), {"workflow_id": workflow_id, "message": "Versuch 1 von 3 fehlgeschlagen: Encoder crash"}).scalar_one() == 1
        assert connection.execute(text(
            "SELECT count(*) FROM log_lines WHERE workflow_id = :workflow_id AND level = 'warn' AND text = :message"
        ), {"workflow_id": workflow_id, "message": "Versuch 2 von 3 fehlgeschlagen: Encoder crash"}).scalar_one() == 1


def test_unconnected_fail_output_fails_asset_with_label(db_engine):
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        outputs = connection.execute(text(
            "SELECT outputs FROM module_types WHERE id = 'copy_file'"
        )).scalar_one()
        for output in outputs:
            if output.get("id") == "success":
                output["label"] = "Proxy"
                output["fail_unconnected"] = True
        connection.execute(
            text("UPDATE module_types SET outputs = :outputs WHERE id = 'copy_file'")
            .bindparams(bindparam("outputs", type_=JSONB)), {"outputs": outputs}
        )
    # Reload the graph after the output descriptor is marked as terminal-on-missing-route.
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        assert graph.modules["copy"].fail_outputs == {"success": "Proxy"}
    _asset(db_engine, workflow_id)
    _job(db_engine, workflow_id)

    _apply(db_engine, "job-result", "asset-source", {"outcome": "result", "output": "success"})

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["status"] == "failed"
    assert {"kind": "error", "text": "Ausgang „Proxy“ ohne Verbindung"} in _histories(db_engine, "asset-source")


def test_unconnected_fail_output_is_scoped_to_its_module(db_engine):
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO module_types "
                "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution) "
                "VALUES ('test_regular_output', 'Normal', 'Test', 'test', '', true, "
                ":outputs, '[]'::jsonb, 0, 'worker')"
            ).bindparams(bindparam("outputs", type_=JSONB)),
            {"outputs": [{"id": "success", "label": "Normal"}]},
        )
    workflow_id = _workflow(
        db_engine,
        modules=[
            _module("copy", "copy_file", "A"),
            _module("regular", "test_regular_output", "B"),
        ],
    )
    with db_engine.begin() as connection:
        outputs = connection.execute(text(
            "SELECT outputs FROM module_types WHERE id = 'copy_file'"
        )).scalar_one()
        for output in outputs:
            if output.get("id") == "success":
                output["label"] = "Proxy"
                output["fail_unconnected"] = True
        connection.execute(
            text("UPDATE module_types SET outputs = :outputs WHERE id = 'copy_file'")
            .bindparams(bindparam("outputs", type_=JSONB)), {"outputs": outputs}
        )
        graph = load_graph(connection, workflow_id)
        assert graph.modules["copy"].fail_outputs == {"success": "Proxy"}
        assert graph.modules["regular"].fail_outputs == {}
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status, current_module_id, list_position, metadata) "
            "VALUES ('asset-regular', :workflow_id, 'regular.mov', 'in_progress', 'regular', 1, '{}'::jsonb)"
        ), {"workflow_id": workflow_id})
        route_asset(connection, "asset-regular", graph, "regular", "success")
    assert _row_by_id(db_engine, "assets", "id", "asset-regular")["status"] == "done"


def test_result_api_accepts_metadata_spawned_metadata_and_retry(api_client, db_engine):
    job_id, workflow_id, asset_id = _api_job(db_engine, status="running")
    accepted = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/result",
        headers=headers,
        json={
            "worker_id": "worker-1",
            "outcome": "result",
            "output": None,
            "metadata": {"quality": "proxy"},
            "spawned": [{"path": "/proxy.mov", "output": "success", "metadata": {"rendition": "low"}}],
        },
    )
    assert accepted.status_code == 200
    assert accepted.json() == {"accepted": True}
    assert _row(db_engine, "assets", "id", asset_id)["metadata"]["quality"] == "proxy"
    with db_engine.connect() as connection:
        child = dict(connection.execute(text(
            "SELECT metadata FROM assets WHERE workflow_id = :workflow_id AND id <> :asset_id"
        ), {"workflow_id": workflow_id, "asset_id": asset_id}).mappings().one())
    assert child["metadata"] == {
        "quality": "proxy", "rendition": "low", "path": "/proxy.mov"
    }

    retry_job_id, _, retry_asset_id = _api_job(db_engine, status="running")
    retry_response = api_client.post(
        f"/api/v1/worker/jobs/{retry_job_id}/result",
        headers=headers,
        json={"worker_id": "worker-1", "outcome": "error", "error": "temporary", "retry": True},
    )
    assert retry_response.status_code == 200
    assert retry_response.json() == {"accepted": True}
    retry_asset = _row(db_engine, "assets", "id", retry_asset_id)
    assert (retry_asset["status"], retry_asset["step_status"], retry_asset["attempts"]) == (
        "in_progress", "waiting", 1
    )
