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
