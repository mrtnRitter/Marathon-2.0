"""Immediate workflow stop API tests backed by isolated PostgreSQL."""

from datetime import datetime, timedelta, timezone

from auth_helpers import create_test_user, share_workflow, sign_in
from records import insert_records
from sqlalchemy import text

from api_workflow_helpers import api_client


fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _create_workflow(client, name="Stop"):
    response = client.post("/api/v1/workflows", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _insert_open_asset(db_engine, workflow_id, asset_id="open-asset"):
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, "
                "list_position, metadata) VALUES (:id, :workflow_id, :id, 'pending', NULL, NULL, 1, '{}'::jsonb)"
            ),
            {"id": asset_id, "workflow_id": workflow_id},
        )


def test_stop_cancels_open_assets_and_cancelled_assets_can_be_reprocessed(api_client, db_engine):
    workflow = _create_workflow(api_client)
    _insert_open_asset(db_engine, workflow["id"])
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow["id"]})

    response = api_client.post(f"/api/v1/workflows/{workflow['id']}/stop")

    assert response.status_code == 200, response.text
    stopped = response.json()
    assert (stopped["active"], stopped["pausing"], stopped["paused"]) == (False, False, False)
    assert stopped["asset_counts"]["cancelled"] == 1
    reprocessed = api_client.post("/api/v1/assets/reprocess", json={"asset_ids": ["open-asset"]})
    assert reprocessed.status_code == 200, reprocessed.text
    assert reprocessed.json() == {"asset_ids": ["open-asset"]}
    with db_engine.connect() as connection:
        status = connection.execute(text("SELECT status FROM assets WHERE id = 'open-asset'")).scalar_one()
    assert status == "pending"


def test_stop_unknown_workflow_returns_not_found(api_client):
    response = api_client.post("/api/v1/workflows/missing-workflow/stop")

    assert response.status_code == 404
    assert response.json() == {"detail": "Workflow nicht gefunden"}


def test_stop_requires_use_access_like_active_endpoint(api_client, db_engine):
    workflow = _create_workflow(api_client, "Shared")
    with db_engine.begin() as connection:
        viewer = create_test_user(connection, "stop-viewer@test.local")
        share_workflow(connection, workflow["id"], viewer.id, "view")
    sign_in(api_client.app, viewer)
    active = api_client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": False})

    response = api_client.post(f"/api/v1/workflows/{workflow['id']}/stop")

    assert response.status_code == active.status_code == 403


def test_stop_resets_graph_counters_and_keeps_asset_list(api_client, db_engine):
    insert_records(db_engine, fixed_now)
    response = api_client.post("/api/v1/workflows/wf-a/stop")
    assert response.status_code == 200, response.text

    graph = api_client.get("/api/v1/workflows/wf-a/graph").json()
    assert all(
        module["counters"][key] == 0
        for module in graph["modules"]
        for key in ("done", "failed", "discovered")
    )
    listed = api_client.get("/api/v1/assets", params={"workflow_id": "wf-a"})
    assert listed.status_code == 200
    assert {asset["id"] for asset in listed.json()} >= {"a-done", "a-failed"}

    with db_engine.begin() as connection:
        counters_since = connection.execute(
            text("SELECT counters_since FROM workflows WHERE id = 'wf-a'")
        ).scalar_one()
        after_stop = counters_since + timedelta(seconds=1)
        connection.execute(
            text(
                "INSERT INTO assets (id, workflow_id, name, status, current_module_id, list_position, metadata, created_at, updated_at) "
                "VALUES ('new-done', 'wf-a', 'New done', 'done', 'm3', 20, '{}'::jsonb, :ts, :ts), "
                "('new-failed', 'wf-a', 'New failed', 'failed', 'm3', 21, '{}'::jsonb, :ts, :ts)"
            ),
            {"ts": after_stop},
        )
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, created_at, started_at, finished_at) "
                "VALUES ('new-result', 'wf-a', 'm3', 'succeeded', :ts, :ts, :ts)"
            ),
            {"ts": after_stop},
        )
        connection.execute(
            text(
                "INSERT INTO job_assets (job_id, asset_id, outcome, output_id, finished_at) "
                "VALUES ('new-result', 'new-done', 'result', 'success', :ts)"
            ),
            {"ts": after_stop},
        )
        connection.execute(
            text("INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) VALUES ('wf-a', 'm1', :ts)"),
            {"ts": after_stop},
        )
        connection.execute(
            text(
                "INSERT INTO watch_files (workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id) "
                "VALUES ('wf-a', 'm1', '/new.mov', 1, 1, :ts, 'new-done')"
            ),
            {"ts": after_stop},
        )

    updated_graph = api_client.get("/api/v1/workflows/wf-a/graph").json()
    counters = {module["id"]: module["counters"] for module in updated_graph["modules"]}
    assert counters["m3"]["done"] == 1
    assert counters["m3"]["failed"] == 1
    assert counters["m1"]["discovered"] == 1

    activity = api_client.get("/api/v1/workflows/wf-a/modules/m3/activity")
    assert activity.status_code == 200
    activity_ids = {asset["id"] for asset in activity.json()["assets"]}
    assert "a-failed" not in activity_ids
    assert "new-failed" in activity_ids
    assert all(set(job["asset_ids"]) <= activity_ids for job in activity.json()["jobs"])
    assert {asset_id for job in activity.json()["jobs"] for asset_id in job["asset_ids"]} == {"new-done"}


def test_trashing_workflow_cancels_open_assets(api_client, db_engine):
    workflow = _create_workflow(api_client, "Trash active")
    _insert_open_asset(db_engine, workflow["id"], "trash-open-asset")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow["id"]})

    response = api_client.delete(f"/api/v1/workflows/{workflow['id']}")

    assert response.status_code == 204
    with db_engine.connect() as connection:
        status = connection.execute(
            text("SELECT status FROM assets WHERE id = 'trash-open-asset'")
        ).scalar_one()
    assert status == "cancelled"


def test_api_pause_resume_stop_reprocess_and_restart_reports_workflow_states(api_client, db_engine):
    workflow = _create_workflow(api_client, "Control lifecycle")
    workflow_id = workflow["id"]
    _insert_open_asset(db_engine, workflow_id, "control-asset")

    started = api_client.put(f"/api/v1/workflows/{workflow_id}/active", json={"active": True})
    assert started.status_code == 200, started.text
    assert (started.json()["active"], started.json()["pausing"], started.json()["paused"]) == (True, False, False)

    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE assets SET status = 'in_progress', current_module_id = 'control-module', "
                "step_status = 'running' WHERE id = 'control-asset'"
            )
        )
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, started_at) "
                "VALUES ('control-job', :workflow_id, 'control-module', 'running', now())"
            ),
            {"workflow_id": workflow_id},
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES ('control-job', 'control-asset')")
        )

    paused = api_client.put(f"/api/v1/workflows/{workflow_id}/active", json={"active": False})
    assert paused.status_code == 200, paused.text
    assert (paused.json()["active"], paused.json()["pausing"], paused.json()["paused"]) == (False, True, False)

    resumed = api_client.put(f"/api/v1/workflows/{workflow_id}/active", json={"active": True})
    assert resumed.status_code == 200, resumed.text
    assert (resumed.json()["active"], resumed.json()["pausing"], resumed.json()["paused"]) == (True, False, False)

    stopped = api_client.post(f"/api/v1/workflows/{workflow_id}/stop")
    assert stopped.status_code == 200, stopped.text
    assert (stopped.json()["active"], stopped.json()["pausing"], stopped.json()["paused"]) == (False, False, False)
    assert stopped.json()["asset_counts"]["cancelled"] == 1

    reprocessed = api_client.post("/api/v1/assets/reprocess", json={"asset_ids": ["control-asset"]})
    assert reprocessed.status_code == 200, reprocessed.text
    assert reprocessed.json() == {"asset_ids": ["control-asset"]}
    with db_engine.connect() as connection:
        status = connection.execute(
            text("SELECT status FROM assets WHERE id = 'control-asset'")
        ).scalar_one()
    assert status == "pending"

    restarted = api_client.put(f"/api/v1/workflows/{workflow_id}/active", json={"active": True})
    assert restarted.status_code == 200, restarted.text
    assert (restarted.json()["active"], restarted.json()["pausing"], restarted.json()["paused"]) == (True, False, False)
