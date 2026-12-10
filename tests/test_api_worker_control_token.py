"""Integration tests for worker-token control endpoints."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from marathon.server.app import create_app


def _enroll(client, hostname="Token Control Worker"):
    response = client.post(
        "/api/v1/worker/enroll",
        json={"hostname": hostname, "platform": "linux", "client_version": "1.2.3"},
    )
    assert response.status_code == 200
    return response.json()


def _control(client, action, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return client.post(f"/api/v1/worker/control/{action}", headers=headers)


@pytest.mark.parametrize(
    ("action", "expected_status"),
    [("start", "ready"), ("stop-drain", "stopped"), ("stop-now", "stopped")],
)
def test_worker_token_control_actions_update_only_authenticated_worker(db_engine, action, expected_status):
    app = create_app(engine=db_engine)
    with TestClient(app) as client:
        worker = _enroll(client)
        if action == "start":
            with db_engine.begin() as connection:
                connection.execute(
                    text("UPDATE workers SET approved = true WHERE id = :worker_id"),
                    {"worker_id": worker["worker_id"]},
                )
        response = _control(client, action, worker["worker_token"])

    assert response.status_code == 200
    assert response.json()["id"] == worker["worker_id"]
    assert response.json()["status"] == expected_status


@pytest.mark.parametrize("action", ["start", "stop-drain", "stop-now"])
@pytest.mark.parametrize("token", [None, "invalid-worker-token"])
def test_worker_token_control_requires_valid_token(db_engine, action, token):
    app = create_app(engine=db_engine)
    with TestClient(app) as client:
        _enroll(client)
        response = _control(client, action, token)

    assert response.status_code == 401


def test_worker_token_control_start_rejects_unapproved_worker(db_engine):
    app = create_app(engine=db_engine)
    with TestClient(app) as client:
        worker = _enroll(client)
        with db_engine.begin() as connection:
            connection.execute(
                text("UPDATE workers SET approved = false WHERE id = :worker_id"),
                {"worker_id": worker["worker_id"]},
            )
        response = _control(client, "start", worker["worker_token"])

    assert response.status_code == 409
    assert response.json() == {"detail": "Worker wartet auf Freigabe durch einen Administrator"}


def test_worker_token_control_never_changes_another_worker(db_engine):
    app = create_app(engine=db_engine)
    with TestClient(app) as client:
        worker_a = _enroll(client, "Worker A")
        worker_b = _enroll(client, "Worker B")
        with db_engine.begin() as connection:
            connection.execute(
                text("UPDATE workers SET approved = true WHERE id = :worker_id"),
                {"worker_id": worker_a["worker_id"]},
            )
        with db_engine.connect() as connection:
            status_b_before = connection.execute(
                text("SELECT status FROM workers WHERE id = :worker_id"),
                {"worker_id": worker_b["worker_id"]},
            ).scalar_one()
        response = _control(client, "start", worker_a["worker_token"])
        with db_engine.connect() as connection:
            status_b_after = connection.execute(
                text("SELECT status FROM workers WHERE id = :worker_id"),
                {"worker_id": worker_b["worker_id"]},
            ).scalar_one()

    assert response.status_code == 200
    assert response.json()["id"] == worker_a["worker_id"]
    assert response.json()["status"] == "ready"
    assert status_b_after == status_b_before
