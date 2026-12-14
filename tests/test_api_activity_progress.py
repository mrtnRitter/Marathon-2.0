"""Module activity API tests for rates and window filtering."""

from datetime import datetime, timedelta, timezone

from api_workflow_helpers import api_client
from sqlalchemy import text

from records import insert_records


fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_module_activity_rates_and_worker_windows(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    now = datetime.now(timezone.utc)
    cutoffs = {
        "minute": now - timedelta(seconds=20),
        "hour": now - timedelta(minutes=5),
        "day": now - timedelta(hours=2),
        "start": now - timedelta(hours=3),
        "all": None,
    }
    rows = [
        ("rate-minute", now - timedelta(seconds=10), 6),
        ("rate-hour", now - timedelta(minutes=3), 10),
        ("rate-day", now - timedelta(hours=1), 20),
        ("rate-old", now - timedelta(hours=25), 100),
    ]
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET counters_since = :since WHERE id = 'wf-a'"),
                           {"since": cutoffs["start"]})
        connection.execute(text(
            "INSERT INTO job_progress (job_id, done, rate, rate_unit, eta_s, updated_at) "
            "VALUES ('j5', 0.75, 8, 'fps', 12, :now)"
        ), {"now": now})
        for job_id, finished_at, rate in rows:
            connection.execute(text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, created_at, started_at, finished_at) "
                "VALUES (:id, 'wf-a', 'm2', 'succeeded', 'w1', :created, :created, :finished)"
            ), {"id": job_id, "created": finished_at - timedelta(seconds=1), "finished": finished_at})
            connection.execute(text(
                "INSERT INTO job_assets (job_id, asset_id, outcome, finished_at, rate, rate_unit) "
                "VALUES (:id, 'a-running', 'result', :finished, :rate, 'fps')"
            ), {"id": job_id, "finished": finished_at, "rate": rate})

    for window, expected in (("minute", 6), ("hour", 8), ("day", 12), ("start", 12)):
        activity = api_client.get(
            "/api/v1/workflows/wf-a/modules/m2/activity", params={"window": window}
        ).json()
        jobs = {job["id"]: job for job in activity["jobs"]}
        assert jobs["j5"]["rate"] == 8
        assert jobs["j5"]["unit"] == "fps"
        assert jobs["rate-minute"]["rate"] == 6
        assert jobs["rate-minute"]["unit"] == "fps"
        assert {asset["id"]: asset for asset in activity["assets"]}["a-running"]["rate"] == 6
        worker = next(worker for worker in activity["workers"] if worker["name"] == "WORKER-01")
        assert worker["avg_rate"] == expected
        assert worker["unit"] == "fps"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET counters_since = NULL WHERE id = 'wf-a'"))
    all_time = api_client.get(
        "/api/v1/workflows/wf-a/modules/m2/activity", params={"window": "start"}
    ).json()
    worker = next(worker for worker in all_time["workers"] if worker["name"] == "WORKER-01")
    assert worker["avg_rate"] == 34


def test_module_activity_window_validation_and_null_rates(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    response = api_client.get("/api/v1/workflows/wf-a/modules/m2/activity", params={"window": "week"})
    assert response.status_code == 422
    activity = api_client.get("/api/v1/workflows/wf-a/modules/m2/activity").json()
    assert all("rate" in job and "unit" in job for job in activity["jobs"])
    assert all("rate" in asset and "unit" in asset for asset in activity["assets"])
    assert all("avg_rate" in worker and "unit" in worker for worker in activity["workers"])
    assert next(asset for asset in activity["assets"] if asset["id"] == "a-running")["rate"] is None

def test_module_activity_logs_window_filters_only_recent_logs(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET counters_since = NULL WHERE id = 'wf-a'"))
        connection.execute(text(
            "INSERT INTO log_lines (workflow_id, module_id, ts, level, text) "
            "VALUES ('wf-a', 'm2', :old_ts, 'warn', 'window-old-log'), "
            "('wf-a', 'm2', :new_ts, 'error', 'window-new-log')"
        ), {"old_ts": now - timedelta(minutes=2), "new_ts": now - timedelta(seconds=10)})

    filtered = api_client.get(
        "/api/v1/workflows/wf-a/modules/m2/activity", params={"logs_window": "minute"}
    ).json()
    assert [log["text"] for log in filtered["logs"] if log["text"].startswith("window-")] == [
        "window-new-log"
    ]

    unfiltered = api_client.get("/api/v1/workflows/wf-a/modules/m2/activity").json()
    assert {log["text"] for log in unfiltered["logs"] if log["text"].startswith("window-")} == {
        "window-old-log", "window-new-log",
    }


def test_module_activity_assets_window_does_not_filter_default_jobs(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    now = datetime.now(timezone.utc)
    old = now - timedelta(minutes=2)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET counters_since = NULL WHERE id = 'wf-a'"))
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status, current_module_id, list_position, "
            "metadata, created_at, updated_at) VALUES "
            "('window-done', 'wf-a', 'window-done', 'done', 'm2', 20, '{}', :old, :old), "
            "('window-pending', 'wf-a', 'window-pending', 'pending', 'm2', 21, '{}', :old, :old)"
        ), {"old": old})
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status, created_at, finished_at) "
            "VALUES ('window-done-job', 'wf-a', 'm2', 'succeeded', :old, :old)"
        ), {"old": old})
        connection.execute(text(
            "INSERT INTO job_assets (job_id, asset_id) VALUES ('window-done-job', 'window-done')"
        ))

    activity = api_client.get(
        "/api/v1/workflows/wf-a/modules/m2/activity", params={"assets_window": "minute"}
    ).json()
    asset_ids = {asset["id"] for asset in activity["assets"]}
    assert "window-done" not in asset_ids
    assert "window-pending" in asset_ids
    assert "window-done-job" in {job["id"] for job in activity["jobs"]}


def test_module_activity_jobs_window_keeps_running_jobs(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET counters_since = NULL WHERE id = 'wf-a'"))
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, created_at, finished_at) "
            "VALUES ('window-old-success', 'wf-a', 'm2', 'succeeded', 'w1', :old, :old), "
            "('window-old-running', 'wf-a', 'm2', 'running', 'w1', :old, NULL)"
        ), {"old": old})
        connection.execute(text(
            "INSERT INTO job_assets (job_id, asset_id) VALUES "
            "('window-old-success', 'a-running'), ('window-old-running', 'a-running')"
        ))

    activity = api_client.get(
        "/api/v1/workflows/wf-a/modules/m2/activity", params={"jobs_window": "hour"}
    ).json()
    job_ids = {job["id"] for job in activity["jobs"]}
    assert "window-old-success" not in job_ids
    assert "window-old-running" in job_ids


def test_module_activity_validates_each_window(db_engine, api_client):
    insert_records(db_engine, fixed_now)
    response = api_client.get(
        "/api/v1/workflows/wf-a/modules/m2/activity", params={"logs_window": "week"}
    )
    assert response.status_code == 422

