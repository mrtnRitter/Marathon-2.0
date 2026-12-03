"""Workflow schedule API tests."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from api_workflow_helpers import api_client

def test_set_active_tracks_schedule_waiting(api_client, db_engine):
    scheduled = api_client.post(
        "/api/v1/workflows",
        json={
            "name": "Zeitplan aktiv",
            "schedule": {"every": 1, "unit": "hours", "start": "2030-01-01T06:00:00Z"},
        },
    ).json()
    unscheduled = api_client.post("/api/v1/workflows", json={"name": "Ohne Zeitplan"}).json()

    for workflow in (scheduled, unscheduled):
        response = api_client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": True})
        assert response.status_code == 200

    with db_engine.connect() as connection:
        states = connection.execute(
            text("SELECT id, active, schedule_waiting, run_started_at FROM workflows WHERE id IN (:scheduled, :unscheduled)"),
            {"scheduled": scheduled["id"], "unscheduled": unscheduled["id"]},
        ).mappings().all()
    by_id = {row["id"]: row for row in states}
    assert (by_id[scheduled["id"]]["active"], by_id[scheduled["id"]]["schedule_waiting"], by_id[scheduled["id"]]["run_started_at"]) == (True, True, None)
    assert (by_id[unscheduled["id"]]["active"], by_id[unscheduled["id"]]["schedule_waiting"], by_id[unscheduled["id"]]["run_started_at"]) == (True, False, None)

def test_workflow_schedule_is_returned_for_list_and_detail(api_client, db_engine, locked_workflow):
    client, workflow, headers = locked_workflow("Mit Zeitplan")
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE workflows SET schedule_every = 2, schedule_unit = 'days', "
                "schedule_start = '2026-01-01 10:00:00+00'::timestamptz, "
                "next_run_at = '2026-01-03 10:00:00+00'::timestamptz WHERE id = :id"
            ),
            {"id": workflow["id"]},
        )

    listed = api_client.get("/api/v1/workflows").json()[0]
    detail = api_client.get(f"/api/v1/workflows/{workflow['id']}").json()
    expected = {
        "every": 2,
        "unit": "days",
        "start": "2026-01-01T10:00:00Z",
        "next_run_at": "2026-01-03T10:00:00Z",
    }

    assert listed["schedule"] == expected
    assert detail["schedule"] == expected

    updated = client.put(
        f"/api/v1/workflows/{workflow['id']}",
        json={"name": "Zeitplan behalten", "description": "", "schedule": expected},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["schedule"] == expected

def test_create_with_schedule_normalizes(api_client):
    response = api_client.post(
        "/api/v1/workflows",
        json={
            "name": "S1",
            "schedule": {
                "every": 60,
                "unit": "minutes",
                "start": "2030-01-01T06:00:00+01:00",
            },
        },
    )

    assert response.status_code == 201
    schedule = response.json()["schedule"]
    assert schedule["every"] == 1
    assert schedule["unit"] == "hours"
    expected = datetime.fromisoformat("2030-01-01T05:00:00+00:00")
    assert datetime.fromisoformat(schedule["start"].replace("Z", "+00:00")) == expected
    assert datetime.fromisoformat(schedule["next_run_at"].replace("Z", "+00:00")) == expected

def test_schedule_in_past_gets_next_slot(api_client):
    response = api_client.post(
        "/api/v1/workflows",
        json={
            "name": "Vergangener Zeitplan",
            "schedule": {
                "every": 1,
                "unit": "hours",
                "start": "2020-01-01T00:00:00Z",
            },
        },
    )

    assert response.status_code == 201
    next_run = datetime.fromisoformat(response.json()["schedule"]["next_run_at"].replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    assert now < next_run <= now + timedelta(hours=1)
    assert next_run.minute == 0
    assert next_run.second == 0

@pytest.mark.parametrize(
    ("schedule", "message"),
    [
        ({"every": 0, "unit": "hours", "start": "2030-01-01T06:00:00Z"}, "Intervall muss mindestens 1 sein"),
        ({"every": 1, "unit": "years", "start": "2030-01-01T06:00:00Z"}, "Unbekannte Einheit: years"),
        ({"every": 1501, "unit": "minutes", "start": "2030-01-01T06:00:00Z"}, "Intervall zu groß: höchstens 1439 Minuten"),
        ({"every": 1, "unit": "hours", "start": "2030-01-01T06:00:00"}, "Startzeit braucht eine Zeitzone"),
    ],
)
def test_schedule_validation_messages(api_client, schedule, message):
    response = api_client.post("/api/v1/workflows", json={"name": "Ungültiger Zeitplan", "schedule": schedule})

    assert response.status_code == 422
    assert response.json()["detail"] == message

def test_name_error_before_schedule_error(api_client):
    response = api_client.post(
        "/api/v1/workflows",
        json={
            "name": "",
            "schedule": {"every": 0, "unit": "hours", "start": "2030-01-01T06:00:00Z"},
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Name fehlt"

def test_put_without_schedule_clears_it(api_client, db_engine, locked_workflow):
    created = api_client.post(
        "/api/v1/workflows",
        json={
            "name": "Zeitplan löschen",
            "schedule": {"every": 1, "unit": "hours", "start": "2030-01-01T06:00:00Z"},
        },
    )
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    _, _, headers = locked_workflow(workflow=created.json())
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true, schedule_waiting = true, run_started_at = now() WHERE id = :id"), {"id": workflow_id})

    response = api_client.put(
        f"/api/v1/workflows/{workflow_id}",
        json={"name": "Zeitplan gelöscht"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["schedule"] is None
    with db_engine.begin() as connection:
        row = connection.execute(
            text("SELECT schedule_every, schedule_unit, schedule_start, next_run_at, schedule_waiting, run_started_at FROM workflows WHERE id = :id"),
            {"id": workflow_id},
        ).one()
    assert tuple(row) == (None, None, None, None, False, None)

def test_put_same_schedule_keeps_next_run(api_client, db_engine, locked_workflow):
    body = {
        "name": "Zeitplan erhalten",
        "schedule": {"every": 1, "unit": "hours", "start": "2020-01-01T00:00:00Z"},
    }
    created = api_client.post("/api/v1/workflows", json=body)
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    _, _, headers = locked_workflow(workflow=created.json())
    fixed_next_run = datetime.fromisoformat("2020-01-02T03:00:00+00:00")
    run_started_at = datetime.fromisoformat("2020-01-02T02:00:00+00:00")
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET next_run_at = :next_run_at, active = true, schedule_waiting = false, run_started_at = :run_started_at WHERE id = :id"),
            {"next_run_at": fixed_next_run, "run_started_at": run_started_at, "id": workflow_id},
        )

    unchanged = api_client.put(f"/api/v1/workflows/{workflow_id}", json=body, headers=headers)
    assert unchanged.status_code == 200
    unchanged_next_run = datetime.fromisoformat(unchanged.json()["schedule"]["next_run_at"].replace("Z", "+00:00"))
    assert unchanged_next_run == fixed_next_run

    changed_body = {
        "name": "Zeitplan erhalten",
        "schedule": {"every": 2, "unit": "hours", "start": "2020-01-01T00:00:00Z"},
    }
    changed = api_client.put(f"/api/v1/workflows/{workflow_id}", json=changed_body, headers=headers)
    assert changed.status_code == 200
    changed_next_run = datetime.fromisoformat(changed.json()["schedule"]["next_run_at"].replace("Z", "+00:00"))
    assert changed_next_run > datetime.now(timezone.utc)
    with db_engine.connect() as connection:
        state = connection.execute(
            text("SELECT schedule_waiting, run_started_at FROM workflows WHERE id = :id"),
            {"id": workflow_id},
        ).one()
    assert tuple(state) == (False, run_started_at)
