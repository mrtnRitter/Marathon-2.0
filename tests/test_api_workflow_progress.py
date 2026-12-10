"""Progress and throughput API tests backed by local PostgreSQL."""

from datetime import datetime, timedelta, timezone
from api_workflow_helpers import api_client
from auth_helpers import create_test_user, share_workflow, sign_in
from sqlalchemy import event, text

from records import insert_records


fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _add_progress_modules(connection) -> None:
    for type_id, name in (
        ("wait", "Warten"),
        ("watchfolder", "Watchfolder"),
    ):
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, has_input, outputs, settings) "
            "VALUES (:id, :name, 'test', 'test', true, '[]'::jsonb, '[]'::jsonb) "
            "ON CONFLICT (id) DO NOTHING"
        ), {"id": type_id, "name": name})
    connection.execute(text(
        "INSERT INTO workflow_modules "
        "(workflow_id, version, id, type_id, name, description, position_x, position_y, settings, locked) "
        "VALUES ('wf-a', 2, 'm-wait', 'wait', 'Wait', '', 600, 0, jsonb_build_object('wait_s', 20), false), "
        "('wf-a', 2, 'm-wait2', 'wait', 'Wait 2', '', 700, 0, jsonb_build_object('wait_s', 20), false), "
        "('wf-a', 2, 'm-wait3', 'wait', 'Wait 3', '', 750, 0, jsonb_build_object('wait_s', 20), false), "
        "('wf-a', 2, 'm-scan', 'watchfolder', 'Scan', '', 800, 0, '{}'::jsonb, false)"
    ))


def test_workflow_progress_combines_jobs_waits_and_scans_without_module_queries(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        _add_progress_modules(connection)
        viewer = create_test_user(connection, "progress-viewer@test.local")
        share_workflow(connection, "wf-a", viewer.id, "view")
        connection.execute(text(
            "INSERT INTO assets "
            "(id, workflow_id, name, status, current_module_id, step_status, list_position, metadata, wait_until) "
            "VALUES ('wait-job', 'wf-a', 'wait job', 'in_progress', 'm-wait', 'running', 1, '{}'::jsonb, :soon), "
            "('wait-first', 'wf-a', 'wait first', 'in_progress', 'm-wait2', 'running', 2, '{}'::jsonb, :past), "
            "('wait-second', 'wf-a', 'wait second', 'in_progress', 'm-wait2', 'running', 3, '{}'::jsonb, :later), "
            "('wait-half', 'wf-a', 'wait half', 'in_progress', 'm-wait3', 'running', 4, '{}'::jsonb, :half)"
        ), {"soon": now + timedelta(seconds=20), "past": now - timedelta(seconds=5),
            "later": now + timedelta(seconds=30), "half": now + timedelta(seconds=10)})
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, created_at) "
            "VALUES ('j-running', 'wf-a', 'm2', 'running', 'w1', :now), "
            "('j-cancelling', 'wf-a', 'm2', 'cancelling', 'w2', :now), "
            "('j-wait-module', 'wf-a', 'm-wait', 'assigned', 'w1', :now), "
            "('j-no-message', 'wf-a', 'm3', 'running', 'w2', :now)"
        ), {"now": now})
        connection.execute(text(
            "INSERT INTO job_progress (job_id, done, rate, rate_unit, eta_s, updated_at) "
            "VALUES ('j5', 0.2, 4, 'fps', 3, :old), ('j-running', 0.8, 10, 'MB/s', 9, :new), "
            "('j-wait-module', 0.5, 2, 'x', 4, :new)"
        ), {"old": now - timedelta(seconds=2), "new": now - timedelta(seconds=1)})
        connection.execute(text(
            "INSERT INTO worker_scan_requests "
            "(id, worker_id, workflow_id, module_id, module_name, next_scan_at, settings, expires_at, picked_at, scan_state) "
            "VALUES ('scan-progress', 'w1', 'wf-a', 'm-scan', 'Scan', :now, '{}'::jsonb, :expires, :picked, 'running'), "
            "('scan-pending', 'w2', 'wf-a', 'm-pending', 'Pending scan', :now, '{}'::jsonb, :expires, :picked, 'pending')"
        ), {"now": now, "expires": now + timedelta(hours=1), "picked": now - timedelta(seconds=7)})

    statements = []
    def record_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.lower())

    sign_in(api_client.app, viewer)
    event.listen(db_engine, "before_cursor_execute", record_sql)
    try:
        response = api_client.get("/api/v1/workflows/wf-a/progress")
    finally:
        event.remove(db_engine, "before_cursor_execute", record_sql)

    assert response.status_code == 200
    modules = response.json()["modules"]
    assert set(modules) == {"m2", "m3", "m-wait", "m-wait2", "m-wait3", "m-scan"}
    assert "m-pending" not in modules
    assert modules["m2"] == {
        "kind": "job", "running": 3, "done": 0.5, "rate": 7, "unit": "MB/s", "eta_s": 9,
    }
    assert modules["m-wait"] == {
        "kind": "job", "running": 1, "done": 0.5, "rate": 2, "unit": "x", "eta_s": 4,
    }
    assert modules["m-wait2"]["kind"] == "wait"
    assert modules["m-wait2"]["running"] == 2
    assert modules["m-wait2"]["remaining_s"] == 0
    assert modules["m-wait2"]["done"] == 1
    assert modules["m-wait3"]["kind"] == "wait"
    assert 9 <= modules["m-wait3"]["remaining_s"] <= 10
    assert abs(modules["m-wait3"]["done"] - 0.5) < 0.05
    assert modules["m3"] == {
        "kind": "job", "running": 1, "done": None, "rate": None, "unit": None, "eta_s": None,
    }
    assert modules["m-scan"]["kind"] == "scan"
    assert 5 <= modules["m-scan"]["elapsed_s"] <= 10
    assert sum("from jobs" in statement for statement in statements) == 1
    assert sum("from assets" in statement for statement in statements) == 1
    assert sum("from worker_scan_requests" in statement for statement in statements) == 1
    missing = api_client.get("/api/v1/workflows/missing/progress")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Workflow nicht gefunden"}
    with db_engine.begin() as connection:
        unshared = create_test_user(connection, "progress-unshared@test.local")
    sign_in(api_client.app, unshared)
    denied = api_client.get("/api/v1/workflows/wf-a/progress")
    assert denied.status_code == 404
    assert denied.json() == {"detail": "Workflow nicht gefunden"}




def test_workflow_without_activity_has_empty_modules(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO workflows (id, name, active, current_version) "
            "VALUES ('wf-empty-progress', 'Empty progress', true, 1)"
        ))
        viewer = create_test_user(connection, "progress-empty-viewer@test.local")
        share_workflow(connection, "wf-empty-progress", viewer.id, "view")
    sign_in(api_client.app, viewer)

    response = api_client.get("/api/v1/workflows/wf-empty-progress/progress")

    assert response.status_code == 200
    assert response.json() == {"modules": {}}
