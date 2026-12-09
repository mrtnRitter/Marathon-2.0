"""Database detail query tests for optional module rates."""

from datetime import datetime, timezone

from sqlalchemy import text

from marathon.server.db.detail_queries import get_module_activity
from records import insert_records


def test_module_activity_query_includes_null_rate_fields(db_engine):
    insert_records(db_engine, datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
    with db_engine.connect() as connection:
        activity = get_module_activity(connection, "wf-a", "m2")
    assert activity is not None
    assert all("rate" in job and "unit" in job for job in activity["jobs"])
    assert all("rate" in asset and "unit" in asset for asset in activity["assets"])
    assert all("avg_rate" in worker and "unit" in worker for worker in activity["workers"])
    assert all(job["rate"] is None for job in activity["jobs"] if job["id"] == "j5")
    assert all(asset["rate"] is None for asset in activity["assets"] if asset["id"] == "a-running")
