"""Tests for the collect engine module."""

# IMPORTS
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from engine_helpers import NOW, _module
from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.detail_queries import get_graph
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.flow import load_graph
from marathon.server.engine.jobs import advance_collect_jobs, create_engine_job, request_pause, stop_workflow
from marathon.server.engine.tick import advance_assets, finish_pausing, run_engine_tick


# FUNC

def _collect_workflow(db_engine, *, active=True):
    modules = [_module("collect", "collect", "Sammelpunkt")]
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Collect {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, [])
        connection.execute(
            text("UPDATE workflows SET active = :active, paused = :paused WHERE id = :id"),
            {"active": active, "paused": not active, "id": workflow_id},
        )
    return workflow_id


def _asset(db_engine, workflow_id, asset_id, *, parent_asset_id=None, status="pending"):
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, "
        "metadata, list_position, parent_asset_id) VALUES (:id, :workflow_id, :name, :status, "
        ":current_module_id, :step_status, :metadata, :list_position, :parent_asset_id)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(statement, {
            "id": asset_id,
            "workflow_id": workflow_id,
            "name": f"{asset_id}.mov",
            "status": status,
            "current_module_id": "collect" if asset_id.startswith("master") else None,
            "step_status": "waiting" if asset_id.startswith("master") else None,
            "metadata": {},
            "list_position": 1,
            "parent_asset_id": parent_asset_id,
        })
    return asset_id


def _rows(db_engine, query, **params):
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(query), params).mappings()]


def _start_collect(db_engine, workflow_id, master_id):
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        return create_engine_job(connection, master_id, graph, NOW)


# TESTS

def test_collect_waits_for_recursive_descendants_then_routes_success_and_counts_done(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-tree", status="in_progress")
    child_ids = [f"child-{index}" for index in range(3)]
    for child_id in child_ids:
        _asset(db_engine, workflow_id, child_id, parent_asset_id=master, status="done")
    grandchild = _asset(db_engine, workflow_id, "grandchild", parent_asset_id=child_ids[0], status="on_hold")
    job_id = _start_collect(db_engine, workflow_id, master)

    with db_engine.begin() as connection:
        assert advance_collect_jobs(connection, NOW) == 0
    assert _rows(db_engine, "SELECT status FROM jobs WHERE id = :id", id=job_id)[0]["status"] == "running"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE assets SET status = 'done' WHERE id = :id"), {"id": grandchild})
        assert advance_collect_jobs(connection, NOW) == 1

    job = _rows(db_engine, "SELECT * FROM jobs WHERE id = :id", id=job_id)[0]
    job_asset = _rows(db_engine, "SELECT * FROM job_assets WHERE job_id = :id", id=job_id)[0]
    history = _rows(db_engine, "SELECT kind, text FROM asset_history WHERE asset_id = :id", id=master)
    assert (job["status"], job["output_id"], job["finished_at"]) == ("succeeded", "success", NOW)
    assert (job_asset["outcome"], job_asset["output_id"]) == ("result", "success")
    assert {"kind": "success", "text": "Alle entstandenen Assets erledigt"} in history
    with db_engine.connect() as connection:
        graph_data = get_graph(connection, workflow_id)
    assert next(module for module in graph_data["modules"] if module["id"] == "collect")["counters"]["done"] == 1


def test_collect_failed_descendant_routes_error_with_asset_name(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-failed", status="in_progress")
    first_child = _asset(db_engine, workflow_id, "failed-child", parent_asset_id=master, status="failed")
    second_child = _asset(db_engine, workflow_id, "another-failure", parent_asset_id=master, status="cancelled")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE assets SET created_at = :created_at WHERE id = :id"), {
            "id": first_child, "created_at": NOW.replace(hour=10),
        })
        connection.execute(text("UPDATE assets SET created_at = :created_at WHERE id = :id"), {
            "id": second_child, "created_at": NOW.replace(hour=11),
        })
    job_id = _start_collect(db_engine, workflow_id, master)

    with db_engine.begin() as connection:
        assert advance_collect_jobs(connection, NOW) == 1

    job = _rows(db_engine, "SELECT status, output_id FROM jobs WHERE id = :id", id=job_id)[0]
    job_asset = _rows(db_engine, "SELECT outcome, output_id FROM job_assets WHERE job_id = :id", id=job_id)[0]
    history = _rows(db_engine, "SELECT kind, text FROM asset_history WHERE asset_id = :id", id=master)
    assert (job["status"], job["output_id"], job_asset["outcome"], job_asset["output_id"]) == (
        "succeeded", "error", "result", "error"
    )
    assert {"kind": "error", "text": "Entstandenes Asset fehlgeschlagen: failed-child.mov"} in history


def test_collect_cancelled_descendant_is_an_error(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-cancelled", status="in_progress")
    _asset(db_engine, workflow_id, "cancelled-child", parent_asset_id=master, status="cancelled")
    job_id = _start_collect(db_engine, workflow_id, master)

    with db_engine.begin() as connection:
        assert advance_collect_jobs(connection, NOW) == 1

    assert _rows(db_engine, "SELECT output_id FROM jobs WHERE id = :id", id=job_id)[0]["output_id"] == "error"


def test_collect_without_descendants_finishes_immediately(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-empty", status="in_progress")
    job_id = _start_collect(db_engine, workflow_id, master)
    with db_engine.begin() as connection:
        assert advance_collect_jobs(connection, NOW) == 1
    job = _rows(db_engine, "SELECT status, output_id FROM jobs WHERE id = :id", id=job_id)[0]
    assert (job["status"], job["output_id"]) == ("succeeded", "success")


def test_collect_decides_all_jobs_in_the_same_tick(db_engine):
    workflow_id = _collect_workflow(db_engine)
    masters = [f"master-batch-{index}" for index in range(3)]
    children = [f"batch-child-{index}" for index in range(3)]
    job_ids = []
    for index, (master, child) in enumerate(zip(masters, children)):
        _asset(db_engine, workflow_id, master, status="in_progress")
        _asset(
            db_engine,
            workflow_id,
            child,
            parent_asset_id=master,
            status="done" if index == 2 else "pending",
        )
        job_ids.append(_start_collect(db_engine, workflow_id, master))
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE jobs SET started_at = :started_at WHERE id = :id"),
            [
                {"id": job_id, "started_at": NOW + timedelta(seconds=index)}
                for index, job_id in enumerate(job_ids)
            ],
        )
        assert advance_collect_jobs(connection, NOW) == 1

    statuses = _rows(
        db_engine,
        "SELECT id, status FROM jobs WHERE id = ANY(:ids)",
        ids=job_ids,
    )
    assert {row["id"]: row["status"] for row in statuses} == {
        job_ids[0]: "running",
        job_ids[1]: "running",
        job_ids[2]: "succeeded",
    }


def test_collect_does_not_starve_ready_jobs_after_500_open_jobs(db_engine):
    workflow_id = _collect_workflow(db_engine)
    count = 501
    master_ids = [f"master-bulk-{index:03}" for index in range(count)]
    job_ids = [f"collect-bulk-{index:03}" for index in range(count)]
    asset_statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, "
        "list_position, metadata) VALUES (:id, :workflow_id, :name, 'in_progress', 'collect', "
        "'running', :list_position, :metadata)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    job_statement = text(
        "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
        "settings, started_at, created_at) VALUES (:id, :workflow_id, 'collect', 'running', NULL, "
        "1, 'collect', 1, :settings, :started_at, :started_at)"
    ).bindparams(bindparam("settings", type_=JSONB))
    child_statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, list_position, metadata, parent_asset_id) "
        "VALUES (:id, :workflow_id, :name, :status, :list_position, :metadata, :parent_asset_id)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(asset_statement, [
            {
                "id": master_id,
                "workflow_id": workflow_id,
                "name": f"{master_id}.mov",
                "list_position": index,
                "metadata": {},
            }
            for index, master_id in enumerate(master_ids)
        ])
        connection.execute(job_statement, [
            {
                "id": job_id,
                "workflow_id": workflow_id,
                "settings": {},
                "started_at": NOW + timedelta(seconds=index),
            }
            for index, job_id in enumerate(job_ids)
        ])
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
            [{"job_id": job_id, "asset_id": master_id} for job_id, master_id in zip(job_ids, master_ids)],
        )
        connection.execute(child_statement, [
            {
                "id": f"bulk-open-child-{index:03}",
                "workflow_id": workflow_id,
                "name": f"bulk-open-child-{index:03}.mov",
                "status": "pending",
                "list_position": index,
                "metadata": {},
                "parent_asset_id": master_ids[index],
            }
            for index in range(count - 1)
        ] + [{
            "id": "bulk-ready-child",
            "workflow_id": workflow_id,
            "name": "bulk-ready-child.mov",
            "status": "done",
            "list_position": count,
            "metadata": {},
            "parent_asset_id": master_ids[-1],
        }])
        assert advance_collect_jobs(connection, NOW) == 1

    final_job = _rows(db_engine, "SELECT status, output_id FROM jobs WHERE id = :id", id=job_ids[-1])[0]
    open_jobs = _rows(
        db_engine,
        "SELECT count(*) AS count FROM jobs WHERE id = ANY(:ids) AND status = 'running'",
        ids=job_ids[:-1],
    )[0]["count"]
    assert final_job == {"status": "succeeded", "output_id": "success"}
    assert open_jobs == count - 1


def test_collect_failure_tie_breaks_by_asset_id(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-tie", status="in_progress")
    first = _asset(db_engine, workflow_id, "failed-a", parent_asset_id=master, status="failed")
    _asset(db_engine, workflow_id, "failed-z", parent_asset_id=master, status="cancelled")
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE assets SET created_at = :created_at WHERE id = ANY(:ids)"),
            {"created_at": NOW, "ids": [first, "failed-z"]},
        )
    job_id = _start_collect(db_engine, workflow_id, master)

    with db_engine.begin() as connection:
        assert advance_collect_jobs(connection, NOW) == 1

    history = _rows(db_engine, "SELECT text FROM asset_history WHERE asset_id = :id", id=master)
    assert {"text": "Entstandenes Asset fehlgeschlagen: failed-a.mov"} in history
    assert _rows(db_engine, "SELECT output_id FROM jobs WHERE id = :id", id=job_id)[0]["output_id"] == "error"


def test_collect_entry_logs_recursive_descendant_count(db_engine):
    from marathon.server.engine.tick import advance_assets

    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-entry")
    child = _asset(db_engine, workflow_id, "entry-child", parent_asset_id=master, status="done")
    _asset(db_engine, workflow_id, "entry-grandchild", parent_asset_id=child, status="done")

    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 2

    job = _rows(db_engine, "SELECT * FROM jobs WHERE workflow_id = :id", id=workflow_id)[0]
    asset = _rows(db_engine, "SELECT step_status, wait_until FROM assets WHERE id = :id", id=master)[0]
    log = _rows(db_engine, "SELECT text FROM log_lines WHERE job_id = :id", id=job["id"])[0]
    assert (job["status"], job["worker_id"], job["type_id"]) == ("running", None, "collect")
    assert (asset["step_status"], asset["wait_until"]) == ("running", None)
    assert log["text"] == "Sammelpunkt: wartet auf 2 entstandene Assets"



@pytest.mark.parametrize("pausing", [False, True])
def test_create_collect_job_rejects_workflow_that_is_not_active(db_engine, pausing):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, f"master-inactive-{pausing}", status="in_progress")

    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET active = false, pausing = :pausing, paused = :paused WHERE id = :id"),
            {"id": workflow_id, "pausing": pausing, "paused": not pausing},
        )
        graph = load_graph(connection, workflow_id)
        with pytest.raises(ValueError, match="Workflow ist nicht aktiv"):
            create_engine_job(connection, master, graph, NOW)

    assert _rows(db_engine, "SELECT id FROM jobs WHERE workflow_id = :id", id=workflow_id) == []
    assert _rows(db_engine, "SELECT step_status FROM assets WHERE id = :id", id=master)[0]["step_status"] == "waiting"


def test_paused_workflow_does_not_start_collect_module(db_engine):
    from marathon.server.engine.tick import advance_assets

    workflow_id = _collect_workflow(db_engine, active=False)
    asset_id = _asset(db_engine, workflow_id, "master-paused-pending")
    with db_engine.begin() as connection:
        assert advance_assets(connection, NOW) == 0
    assert _rows(db_engine, "SELECT id FROM jobs WHERE workflow_id = :id", id=workflow_id) == []
    assert _rows(db_engine, "SELECT status FROM assets WHERE id = :id", id=asset_id)[0]["status"] == "pending"


def test_finish_pausing_ignores_running_collect_jobs(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-finish-pause", status="in_progress")
    _asset(db_engine, workflow_id, "open-finish-pause", parent_asset_id=master, status="pending")
    _start_collect(db_engine, workflow_id, master)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE workflows SET active = false, pausing = true, paused = false WHERE id = :id"
        ), {"id": workflow_id})
        assert finish_pausing(connection) == 1
    assert _rows(db_engine, "SELECT paused, pausing FROM workflows WHERE id = :id", id=workflow_id)[0] == {
        "paused": True, "pausing": False,
    }


def test_collect_does_not_block_pause_and_is_evaluated_while_paused(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-paused", status="in_progress")
    child = _asset(db_engine, workflow_id, "open-child", parent_asset_id=master, status="pending")
    job_id = _start_collect(db_engine, workflow_id, master)
    with db_engine.begin() as connection:
        assert request_pause(connection, workflow_id, NOW)
    result = run_engine_tick(db_engine, NOW, EngineConfig())
    assert result["paused"] == 0
    workflow = _rows(db_engine, "SELECT active, pausing, paused FROM workflows WHERE id = :id", id=workflow_id)[0]
    assert workflow == {"active": False, "pausing": False, "paused": True}
    assert _rows(db_engine, "SELECT status FROM jobs WHERE id = :id", id=job_id)[0]["status"] == "running"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE assets SET status = 'done' WHERE id = :id"), {"id": child})
    run_engine_tick(db_engine, NOW, EngineConfig())
    assert _rows(db_engine, "SELECT status, output_id FROM jobs WHERE id = :id", id=job_id)[0] == {
        "status": "succeeded", "output_id": "success"
    }


def test_stopping_workflow_cancels_collect_job(db_engine):
    workflow_id = _collect_workflow(db_engine)
    master = _asset(db_engine, workflow_id, "master-stop", status="in_progress")
    _asset(db_engine, workflow_id, "open-stop-child", parent_asset_id=master, status="pending")
    job_id = _start_collect(db_engine, workflow_id, master)

    with db_engine.begin() as connection:
        assert stop_workflow(connection, workflow_id, NOW)

    job = _rows(db_engine, "SELECT status, finished_at FROM jobs WHERE id = :id", id=job_id)[0]
    job_asset = _rows(db_engine, "SELECT outcome FROM job_assets WHERE job_id = :id", id=job_id)[0]
    assert (job["status"], job["finished_at"], job_asset["outcome"]) == ("cancelled", NOW, "cancelled")


def test_collect_descriptor_matches_contract():
    from marathon.modules.collect import MODULE

    assert MODULE == {
        "execution": "engine",
        "id": "collect",
        "name": "Sammelpunkt",
        "category": "Steuerung",
        "icon": "merge",
        "description": "Hält das Asset an, bis alle aus ihm entstandenen Assets erledigt sind.",
        "has_input": True,
        "outputs": [
            {"id": "success", "label": "Weiter", "description": "Alle entstandenen Assets sind erledigt"},
            {"id": "error", "label": "Fehler", "description": "Ein entstandenes Asset ist fehlgeschlagen"},
        ],
        "settings": [],
        "sort_order": 25,
    }
