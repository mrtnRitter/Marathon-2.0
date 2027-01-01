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
from marathon.server.engine.jobs import apply_job_result, run_instant_module


# FUNC

def _workflow(db_engine, *, module_id="copy", type_id="copy", connections=None, modules=None):
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        if type_id == "analyse":
            outputs = connection.execute(text(
                "SELECT outputs FROM module_types WHERE id = 'analyse'"
            )).scalar_one()
            if not any(output.get("id") == "measured" for output in outputs):
                outputs.append({"id": "measured", "label": "Gemessen"})
                connection.execute(
                    text("UPDATE module_types SET outputs = :outputs WHERE id = 'analyse'")
                    .bindparams(bindparam("outputs", type_=JSONB)), {"outputs": outputs}
                )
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
            "VALUES ('worker-1', 'GPU', 'ready', '[\"copy\"]'::jsonb) "
            "ON CONFLICT (id) DO NOTHING"
        ))


def _job(db_engine, workflow_id, asset_id="asset-source", job_id="job-result", type_id="copy"):
    _worker(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
            "settings, created_at) VALUES (:id, :workflow_id, 'copy', 'running', 'worker-1', 1, "
            ":type_id, 1, '{}'::jsonb, :now)"
        ), {"id": job_id, "workflow_id": workflow_id, "type_id": type_id, "now": NOW})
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
        modules=[_module("copy", "copy", "Transcode"), _module("next", "move", "Move")],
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
                    "VALUES (:id, :workflow_id, 'copy', 'running', 'worker-1', :attempt, 'copy', 1, '{}'::jsonb, :now)"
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
            "VALUES ('job-retry-3', :workflow_id, 'copy', 'running', 'worker-1', 3, 'copy', 1, '{}'::jsonb, :now)"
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
            "SELECT outputs FROM module_types WHERE id = 'copy'"
        )).scalar_one()
        for output in outputs:
            if output.get("id") == "success":
                output["label"] = "Proxy"
                output["fail_unconnected"] = True
        connection.execute(
            text("UPDATE module_types SET outputs = :outputs WHERE id = 'copy'")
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
            _module("copy", "copy", "A"),
            _module("regular", "test_regular_output", "B"),
        ],
    )
    with db_engine.begin() as connection:
        outputs = connection.execute(text(
            "SELECT outputs FROM module_types WHERE id = 'copy'"
        )).scalar_one()
        for output in outputs:
            if output.get("id") == "success":
                output["label"] = "Proxy"
                output["fail_unconnected"] = True
        connection.execute(
            text("UPDATE module_types SET outputs = :outputs WHERE id = 'copy'")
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


def _analysis_result(value, *, output="measured", **fields):
    return {
        "outcome": "result",
        "output": output,
        "metadata": {"analysis": value},
        **fields,
    }


def _analysis_workflow(db_engine):
    return _workflow(db_engine, type_id="analyse")


def test_analysis_metadata_replaces_whole_result_and_preserves_other_metadata(db_engine):
    workflow_id = _analysis_workflow(db_engine)
    original = {"path": "/source.mov", "camera": "A", "analysis": {"old": True}}
    _asset(db_engine, workflow_id, metadata=original)
    _job(db_engine, workflow_id, type_id="analyse")

    first = {"audio": {"tracks": [{"track_index": 0, "audible": True}]}}
    _apply(db_engine, "job-result", "asset-source", _analysis_result(first))
    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {**original, "analysis": first}
    assert asset["status"] == "done"
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT count(*) FROM assets WHERE workflow_id = :workflow_id"
        ), {"workflow_id": workflow_id}).scalar_one() == 1
    assert {"kind": "info", "text": "Analysebefund aktualisiert"} in _histories(db_engine, "asset-source")

    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE assets SET status = 'in_progress', current_module_id = 'copy', "
            "step_status = 'running' WHERE id = 'asset-source'"
        ))
    _job(db_engine, workflow_id, job_id="job-result-second", type_id="analyse")
    second = {"video": {"width": 1920, "height": 1080}}
    _apply(db_engine, "job-result-second", "asset-source", _analysis_result(second))

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {**original, "analysis": second}
    history = [item["text"] for item in _histories(db_engine, "asset-source")]
    assert history.count("Analysebefund aktualisiert") == 2
    assert not any("tracks" in message or "width" in message for message in history)


def test_repeated_analysis_result_cannot_replace_current_finding(db_engine):
    workflow_id = _analysis_workflow(db_engine)
    current = {"video": {"codec": "prores"}}
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov", "analysis": current})
    _job(db_engine, workflow_id, type_id="analyse")

    result = _analysis_result({"audio": {"tracks": []}})
    _apply(db_engine, "job-result", "asset-source", result)
    assert _row_by_id(db_engine, "assets", "id", "asset-source")["metadata"]["analysis"] == {
        "audio": {"tracks": []}
    }

    history_before = _histories(db_engine, "asset-source")
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE assets SET status = 'in_progress', current_module_id = 'copy', "
            "step_status = 'running' WHERE id = 'asset-source'"
        ))
    _job(db_engine, workflow_id, job_id="job-current", type_id="analyse")
    repeated = _analysis_result({"video": {"codec": "wrong"}}, asset_path="/stale.mov")
    _apply(db_engine, "job-result", "asset-source", repeated)
    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {"path": "/source.mov", "analysis": {"audio": {"tracks": []}}}
    assert _histories(db_engine, "asset-source") == history_before


def test_failed_analysis_keeps_existing_finding(db_engine):
    workflow_id = _analysis_workflow(db_engine)
    current = {"video": {"codec": "prores"}}
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov", "analysis": current})
    _job(db_engine, workflow_id, type_id="analyse")

    _apply(db_engine, "job-result", "asset-source", {
        "outcome": "error", "error": "Unlesbare Datei",
    })

    assert _row_by_id(db_engine, "assets", "id", "asset-source")["metadata"] == {
        "path": "/source.mov", "analysis": current,
    }


@pytest.mark.parametrize(("target", "error"), [
    ("result", "Metadatum nicht erlaubt: analysis"),
    ("spawned", "Metadatum nicht erlaubt: analysis"),
])
def test_analysis_metadata_is_restricted_to_measured_analysis_result(db_engine, target, error):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov"})
    _job(db_engine, workflow_id)
    result = {"outcome": "result", "output": "success", "metadata": {}, "spawned": []}
    if target == "result":
        result["metadata"] = {"analysis": {"video": {"width": 1920}}}
    else:
        result["spawned"] = [{
            "path": "/child.mov", "output": "success",
            "metadata": {"analysis": {"video": {"width": 1920}}},
        }]

    _apply(db_engine, "job-result", "asset-source", result)

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["status"] == "failed"
    assert asset["metadata"] == {"path": "/source.mov"}
    assert {"kind": "error", "text": error} in _histories(db_engine, "asset-source")


def test_spawned_assets_never_inherit_analysis_metadata(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={
        "path": "/source.mov", "analysis": {"video": {"width": 1920}}, "camera": "A",
    })
    _job(db_engine, workflow_id)

    _apply(db_engine, "job-result", "asset-source", {
        "outcome": "result", "output": None,
        "spawned": [{"path": "/child.mov", "output": "success"}],
    })

    with db_engine.connect() as connection:
        children = connection.execute(text(
            "SELECT metadata FROM assets WHERE workflow_id = :workflow_id AND id <> 'asset-source'"
        ), {"workflow_id": workflow_id}).scalars().all()
    assert children == [{"camera": "A", "path": "/child.mov"}]


@pytest.mark.parametrize(("new_path", "expected_analysis"), [
    ("/changed.mov", None),
    ("/source.mov", {"video": {"width": 1920}}),
])
def test_path_update_invalidates_analysis_only_when_effective_path_changes(
    db_engine, new_path, expected_analysis,
):
    workflow_id = _workflow(db_engine)
    metadata = {
        "path": "/source.mov", "analysis": {"video": {"width": 1920}}, "camera": "A",
    }
    _asset(db_engine, workflow_id, metadata=metadata)
    _job(db_engine, workflow_id)

    _apply(db_engine, "job-result", "asset-source", {
        "outcome": "result", "output": None, "asset_path": new_path,
    })

    actual = _row_by_id(db_engine, "assets", "id", "asset-source")["metadata"]
    expected = {"path": new_path, "camera": "A"}
    if expected_analysis is not None:
        expected["analysis"] = expected_analysis
    assert actual == expected

@pytest.mark.parametrize("metadata", [
    {},
    {"analysis": None},
    {"analysis": {"audio": [{"track_index": 0, "peak_dbfs": float("nan")}]}},
])
def test_measured_analysis_requires_valid_analysis_metadata(db_engine, metadata):
    workflow_id = _analysis_workflow(db_engine)
    existing = {"video": {"codec": "prores"}}
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov", "analysis": existing})
    _job(db_engine, workflow_id, type_id="analyse")
    result = {"outcome": "result", "output": "measured", "metadata": metadata}

    _apply(db_engine, "job-result", "asset-source", result)

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {"path": "/source.mov", "analysis": existing}
    assert {"kind": "error", "text": "Ungültiger Analysebefund"} in _histories(db_engine, "asset-source")


@pytest.mark.parametrize(("outcome", "output"), [
    ("result", "passed"),
    ("error", None),
])
def test_analysis_metadata_is_forbidden_outside_measured_success(db_engine, outcome, output):
    workflow_id = _analysis_workflow(db_engine)
    existing = {"video": {"codec": "prores"}}
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov", "analysis": existing})
    _job(db_engine, workflow_id, type_id="analyse")
    result = {
        "outcome": outcome, "output": output,
        "metadata": {"analysis": {"video": {"width": 1920}}},
    }

    _apply(db_engine, "job-result", "asset-source", result)

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {"path": "/source.mov", "analysis": existing}
    expected_error = f"Ungültiger Ausgang: {output}" if outcome == "result" else "Metadatum nicht erlaubt: analysis"
    assert {"kind": "error", "text": expected_error} in _histories(db_engine, "asset-source")


def test_cancelling_analysis_result_does_not_change_finding_or_path(db_engine):
    workflow_id = _analysis_workflow(db_engine)
    existing = {"video": {"codec": "prores"}}
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov", "analysis": existing})
    _job(db_engine, workflow_id, type_id="analyse")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET status = 'cancelling' WHERE id = 'job-result'"))
    history_before = _histories(db_engine, "asset-source")

    _apply(db_engine, "job-result", "asset-source", _analysis_result(
        {"video": {"codec": "different"}}, asset_path="/changed.mov",
    ))

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {"path": "/source.mov", "analysis": existing}
    assert _histories(db_engine, "asset-source") == history_before


def test_confirming_effective_source_path_keeps_analysis(db_engine):
    workflow_id = _workflow(db_engine)
    analysis = {"video": {"width": 1920}}
    _asset(db_engine, workflow_id, metadata={
        "source_path": "/source.mov", "analysis": analysis, "camera": "A",
    })
    _job(db_engine, workflow_id)

    _apply(db_engine, "job-result", "asset-source", {
        "outcome": "result", "output": None, "asset_path": "/source.mov",
    })

    assert _row_by_id(db_engine, "assets", "id", "asset-source")["metadata"] == {
        "source_path": "/source.mov", "path": "/source.mov", "analysis": analysis, "camera": "A",
    }

@pytest.mark.parametrize("extra_fields", [
    {"metadata": {"analysis": {"video": {"width": 1920}}, "camera": "B"}},
    {"asset_path": "/changed.mov"},
    {"spawned": [{"path": "/child.mov", "output": "measured"}]},
])
def test_measured_analysis_rejects_conflicting_result_fields(db_engine, extra_fields):
    workflow_id = _analysis_workflow(db_engine)
    existing = {"video": {"codec": "prores"}}
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov", "analysis": existing})
    _job(db_engine, workflow_id, type_id="analyse")
    result = _analysis_result({"audio": {"tracks": []}})
    result.update(extra_fields)

    _apply(db_engine, "job-result", "asset-source", result)

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    assert asset["metadata"] == {"path": "/source.mov", "analysis": existing}
    assert {"kind": "error", "text": "Ungültiger Analysebefund"} in _histories(db_engine, "asset-source")


def test_instant_engine_result_keeps_existing_metadata_contract(db_engine):
    instant_module = _module("copy", "set_metadata", "Metadaten setzen")
    instant_module["settings"] = {"entries": [{"key": "quality", "value": "ready"}]}
    workflow_id = _workflow(db_engine, modules=[instant_module])
    _asset(db_engine, workflow_id, metadata={"path": "/source.mov"})
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE assets SET step_status = 'waiting' WHERE id = 'asset-source'"))
        graph = load_graph(connection, workflow_id)
        job_id = run_instant_module(connection, "asset-source", graph, NOW)

    asset = _row_by_id(db_engine, "assets", "id", "asset-source")
    job = _row_by_id(db_engine, "jobs", "id", job_id)
    assert asset["status"] == "done"
    assert asset["metadata"] == {"path": "/source.mov", "quality": "ready"}
    assert job["status"] == "succeeded"

