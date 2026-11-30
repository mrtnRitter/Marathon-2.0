"""Admin trash API and automatic cleanup integration tests."""

from datetime import datetime, timedelta, timezone
from time import monotonic, sleep
from threading import Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_test_user, sign_in
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.workflow_writes import create_workflow
from marathon.server.scheduler import ScheduleRunner


@pytest.fixture
def trash_client(db_engine, tmp_path):
    """Provide admin and ordinary-user sessions backed by PostgreSQL."""
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO users (id, email, display_name, role) "
            "VALUES ('test-admin', 'admin@test.local', 'Test Admin', 'admin')"
        ))
        ordinary_user = create_test_user(connection, "trash-user@test.local")
    app = create_app(static_dir=tmp_path, engine=db_engine, sync_catalog=True)
    admin = AuthUser("test-admin", "admin@test.local", "Test Admin", "admin", "test-session")
    sign_in(app, admin)
    with TestClient(app) as client:
        yield client, app, db_engine, admin, ordinary_user


def _create_workflow(client: TestClient, name: str) -> dict:
    response = client.post("/api/v1/workflows", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _create_macro(client: TestClient, name: str) -> dict:
    definition = client.get("/api/v1/macros/copy_file").json()["definition"]
    definition["name"] = name
    response = client.post("/api/v1/macros", json={"definition": definition})
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_trash_lists_workflow_owner_and_restores_stopped_workflow(trash_client):
    client, app, db_engine, admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Zurückholen")
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "workflow-owner@test.local")
        connection.execute(text(
            "UPDATE workflows SET owner_user_id = :owner WHERE id = :id"
        ), {"owner": owner.id, "id": workflow["id"]})

    deleted = client.delete(f"/api/v1/workflows/{workflow['id']}")
    assert deleted.status_code == 204
    assert workflow["id"] not in {item["id"] for item in client.get("/api/v1/workflows").json()}
    listed = client.get("/api/v1/trash")
    assert listed.status_code == 200
    entry = next(item for item in listed.json() if item["id"] == workflow["id"])
    assert entry["type"] == "workflow"
    assert entry["owner"] == "workflow-owner@test.local"

    restored = client.post(f"/api/v1/trash/workflow/{workflow['id']}/restore")
    assert restored.status_code == 200
    assert restored.json() == {"id": workflow["id"], "name": "Zurückholen"}
    restored_workflow = next(item for item in client.get("/api/v1/workflows").json() if item["id"] == workflow["id"])
    assert restored_workflow["active"] is False
    assert workflow["id"] not in {item["id"] for item in client.get("/api/v1/trash").json()}


def test_restore_renames_workflow_when_name_is_taken(trash_client):
    client, _app, _db_engine, _admin, _ordinary_user = trash_client
    original = _create_workflow(client, "Name belegt")
    assert client.delete(f"/api/v1/workflows/{original['id']}").status_code == 204
    replacement = _create_workflow(client, "Name belegt")

    restored = client.post(f"/api/v1/trash/workflow/{original['id']}/restore")

    assert restored.status_code == 200
    assert restored.json() == {"id": original["id"], "name": "Name belegt (wiederhergestellt)"}
    assert replacement["id"] != original["id"]


def test_deleted_macro_can_be_restored_from_trash(trash_client):
    client, _app, _db_engine, _admin, _ordinary_user = trash_client
    macro = _create_macro(client, "Papierkorbmodul")

    deleted = client.delete(f"/api/v1/macros/{macro['id']}")
    assert deleted.status_code == 204
    entry = next(item for item in client.get("/api/v1/trash").json() if item["id"] == macro["id"])
    assert entry["type"] == "macro"

    restored = client.post(f"/api/v1/trash/macro/{macro['id']}/restore")

    assert restored.status_code == 200
    assert restored.json() == {"id": macro["id"], "name": "Papierkorbmodul"}
    assert macro["id"] in {item["id"] for item in client.get("/api/v1/macros").json()}


def test_restore_missing_id_or_unknown_type_returns_same_not_found(trash_client):
    client, _app, _db_engine, _admin, _ordinary_user = trash_client

    for path in (
        "/api/v1/trash/workflow/unknown-id/restore",
        "/api/v1/trash/unknown/unknown-id/restore",
    ):
        response = client.post(path)
        assert response.status_code == 404
        assert response.json() == {"detail": "Nicht mehr im Papierkorb"}


def test_non_admin_cannot_list_or_restore_trash(trash_client):
    client, app, _db_engine, _admin, ordinary_user = trash_client
    sign_in(app, ordinary_user)

    assert client.get("/api/v1/trash").status_code == 403
    response = client.post("/api/v1/trash/workflow/unknown-id/restore")
    assert response.status_code == 403


def test_deleting_active_workflow_stops_it(trash_client):
    client, _app, db_engine, _admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Aktiver Workflow")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow["id"]})

    response = client.delete(f"/api/v1/workflows/{workflow['id']}")

    assert response.status_code == 204
    with db_engine.connect() as connection:
        state = connection.execute(text(
            "SELECT active, pausing, deleted_at FROM workflows WHERE id = :id"
        ), {"id": workflow["id"]}).one()
    assert state is not None
    assert state.active is False or state.pausing is True
    assert state.deleted_at is not None


def test_app_startup_purges_workflows_older_than_retention(db_engine, tmp_path):
    expired_at = datetime.now(timezone.utc) - timedelta(days=31)
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Abgelaufen", "")
        connection.execute(text(
            "UPDATE workflows SET deleted_at = :deleted_at WHERE id = :id"
        ), {"deleted_at": expired_at, "id": workflow_id})

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=tmp_path, engine=db_engine, sync_catalog=True)
    with TestClient(app):
        pass

    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT 1 FROM workflows WHERE id = :id"), {"id": workflow_id}).first() is None


def test_schedule_runner_purges_expired_workflows(db_engine):
    expired_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Zeitplanbereinigung", "")
        connection.execute(text(
            "UPDATE workflows SET deleted_at = :deleted_at WHERE id = :id"
        ), {"deleted_at": expired_at, "id": workflow_id})

    runner = ScheduleRunner(lambda: db_engine, interval_s=0.01, clock=lambda: datetime(2026, 2, 2, tzinfo=timezone.utc))
    runner.start()
    deadline = monotonic() + 3
    try:
        while monotonic() < deadline:
            with db_engine.connect() as connection:
                exists = connection.execute(text("SELECT 1 FROM workflows WHERE id = :id"), {"id": workflow_id}).first()
            if exists is None:
                break
            sleep(0.01)
        assert exists is None
    finally:
        assert runner.stop(timeout_s=1)


def test_scheduler_tick_continues_after_purge_failure(db_engine, monkeypatch, caplog):
    import marathon.server.scheduler as scheduler_module

    ticked = Event()
    purge_failed = Event()
    monkeypatch.setattr(scheduler_module, "run_schedule_tick", lambda *_args: ticked.set())

    def fail_purge(*_args):
        purge_failed.set()
        raise RuntimeError("purge failure")

    monkeypatch.setattr(scheduler_module, "purge_trash", fail_purge, raising=False)
    runner = ScheduleRunner(lambda: db_engine, interval_s=0.01, clock=lambda: datetime.now(timezone.utc))
    runner.start()
    try:
        assert ticked.wait(2)
        assert purge_failed.wait(2)
        assert runner.stop(timeout_s=1)
    finally:
        runner.stop(timeout_s=1)
    assert "Papierkorb-Bereinigung fehlgeschlagen (RuntimeError)" in caplog.text


def test_app_startup_purges_trash_without_catalog_sync(db_engine, tmp_path):
    expired_at = datetime.now(timezone.utc) - timedelta(days=31)
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Ohne Katalogabgleich", "")
        connection.execute(text(
            "UPDATE workflows SET deleted_at = :deleted_at WHERE id = :id"
        ), {"deleted_at": expired_at, "id": workflow_id})

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=tmp_path, engine=db_engine, sync_catalog=False)
    with TestClient(app):
        pass

    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT 1 FROM workflows WHERE id = :id"), {"id": workflow_id}).first() is None


def test_active_workflow_delete_rolls_back_when_pause_fails(trash_client, monkeypatch):
    import marathon.server.db.trash_writes as trash_writes

    client, _app, db_engine, _admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Pause-Transaktion")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow["id"]})

    def fail_pause(connection, workflow_id, now):
        raise RuntimeError("pause failed")

    monkeypatch.setattr(trash_writes, "request_pause", fail_pause)
    with pytest.raises(RuntimeError, match="pause failed"):
        with db_engine.begin() as connection:
            trash_writes.trash_workflow(connection, workflow["id"], datetime.now(timezone.utc))

    with db_engine.connect() as connection:
        state = connection.execute(text(
            "SELECT active, deleted_at FROM workflows WHERE id = :id"
        ), {"id": workflow["id"]}).one()
    assert state.active is True
    assert state.deleted_at is None


def test_schedule_runner_stop_is_bounded_during_trash_cleanup(db_engine, monkeypatch):
    import marathon.server.scheduler as scheduler_module

    cleanup_started = Event()
    release_cleanup = Event()
    monkeypatch.setattr(scheduler_module, "run_schedule_tick", lambda *_args: None)

    def blocked_purge(*_args):
        cleanup_started.set()
        release_cleanup.wait()

    monkeypatch.setattr(scheduler_module, "purge_trash", blocked_purge)
    runner = ScheduleRunner(lambda: db_engine, interval_s=60)
    runner.start()
    try:
        assert cleanup_started.wait(2)
        started = monotonic()
        assert runner.stop(timeout_s=0.1) is False
        assert monotonic() - started < 1
    finally:
        release_cleanup.set()
        assert runner.stop(timeout_s=1) is True


def test_startup_cleanup_failure_does_not_block_scheduler_tick(db_engine, tmp_path, monkeypatch):
    import marathon.server.app as server_app
    import marathon.server.scheduler as scheduler_module

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    ticked = Event()

    def fail_startup_purge(*_args):
        raise RuntimeError("startup purge failed")

    monkeypatch.setattr(server_app, "purge_trash", fail_startup_purge)
    monkeypatch.setattr(scheduler_module, "run_schedule_tick", lambda *_args: ticked.set())
    app = create_app(static_dir=tmp_path, engine=db_engine, scheduler_interval_s=0.01)

    with TestClient(app):
        assert ticked.wait(2)
