"""Admin trash API and automatic cleanup integration tests."""

from concurrent.futures import ThreadPoolExecutor
import json
from datetime import datetime, timedelta, timezone
from time import monotonic, sleep
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_test_user, edit_lock_headers, sign_in
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.trash_writes import purge_trash, trash_retention_days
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
    assert state.active is False
    assert state.pausing is False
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


def test_active_workflow_delete_rolls_back_when_stop_fails(trash_client, monkeypatch):
    import marathon.server.db.trash_writes as trash_writes

    client, _app, db_engine, _admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Pause-Transaktion")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow["id"]})

    def fail_stop(connection, workflow_id, now):
        raise RuntimeError("stop failed")

    monkeypatch.setattr(trash_writes, "stop_workflow", fail_stop)
    with pytest.raises(RuntimeError, match="stop failed"):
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



def test_admin_trash_lists_and_restores_presets_but_users_cannot_restore(trash_client):
    client, app, db_engine, admin, ordinary_user = trash_client
    created = client.post("/api/v1/presets", json={
        "name": "Warten im Papierkorb",
        "module_type_id": "wait",
        "settings": {"wait_s": 42},
    })
    assert created.status_code == 201, created.text
    preset = created.json()
    deleted = client.delete(f"/api/v1/presets/{preset['id']}")
    assert deleted.status_code == 204, deleted.text

    listed = client.get("/api/v1/trash")
    assert listed.status_code == 200, listed.text
    entry = next(item for item in listed.json() if item["id"] == preset["id"])
    assert entry["type"] == "preset"
    assert entry["name"] == "Warten im Papierkorb"
    assert entry["owner"] == "Server"
    assert datetime.fromisoformat(entry["purge_at"]) == (
        datetime.fromisoformat(entry["deleted_at"]) + timedelta(days=trash_retention_days)
    )

    sign_in(app, ordinary_user)
    assert client.get("/api/v1/trash").status_code == 403
    forbidden = client.post(f"/api/v1/trash/preset/{preset['id']}/restore")
    assert forbidden.status_code == 403
    assert forbidden.json() == {"detail": "Nur für Admins"}

    sign_in(app, admin)
    restored = client.post(f"/api/v1/trash/preset/{preset['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json() == {"id": preset["id"], "name": "Warten im Papierkorb"}
    with db_engine.connect() as connection:
        deleted_at = connection.execute(
            text("SELECT deleted_at FROM presets WHERE id = :id"), {"id": preset["id"]}
        ).scalar_one()
    assert deleted_at is None
    assert preset["id"] not in {item["id"] for item in client.get("/api/v1/trash").json()}


def test_purging_expired_preset_keeps_workflow_settings(trash_client):
    client, _app, db_engine, _admin, _ordinary_user = trash_client
    created = client.post("/api/v1/presets", json={
        "name": "Abgelaufenes Warten",
        "module_type_id": "wait",
        "settings": {"wait_s": 40},
        "locked_keys": ["wait_s"],
    })
    assert created.status_code == 201, created.text
    preset = created.json()
    workflow = _create_workflow(client, "Werte bleiben")
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    graph = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json={
        "base_version": workflow["version"],
        "modules": [{
            "id": "wait",
            "type_id": "wait",
            "name": "Warten",
            "position": {"x": 0, "y": 0},
            "settings": {"_preset": {"id": preset["id"], "revision": 1}, "wait_s": 3},
        }],
        "connections": [],
    }, headers=headers)
    assert graph.status_code == 200, graph.text
    assert graph.json()["modules"][0]["settings"]["wait_s"] == 40
    assert client.delete(f"/api/v1/presets/{preset['id']}").status_code == 204

    expired_at = datetime.now(timezone.utc) - timedelta(days=trash_retention_days + 1)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE presets SET deleted_at = :deleted_at WHERE id = :id"
        ), {"deleted_at": expired_at, "id": preset["id"]})
        removed = purge_trash(connection, datetime.now(timezone.utc))
        saved_settings = connection.execute(text(
            "SELECT settings FROM workflow_modules WHERE workflow_id = :workflow_id "
            "AND version = (SELECT current_version FROM workflows WHERE id = :workflow_id)"
        ), {"workflow_id": workflow["id"]}).scalar_one()

    assert removed == 1
    assert saved_settings["wait_s"] == 40
    assert saved_settings["_preset"] == {"id": preset["id"], "revision": 1}
    assert client.get("/api/v1/trash").json() == []
    assert client.post(f"/api/v1/trash/preset/{preset['id']}/restore").status_code == 404


def test_purge_trash_serializes_workflows_and_presets_and_cleans_shares(trash_client):
    client, _app, db_engine, _admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Gleichzeitige Bereinigung")
    created = client.post("/api/v1/presets", json={
        "name": "Freigabe bereinigen", "module_type_id": "wait",
    })
    assert created.status_code == 201, created.text
    preset_id = created.json()["id"]
    shared = client.put(f"/api/v1/access/preset/{preset_id}/shares", json={
        "shares": [{"user_id": None, "access": "use"}],
    })
    assert shared.status_code == 200, shared.text

    now = datetime.now(timezone.utc)
    expired_at = now - timedelta(days=trash_retention_days + 1)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE workflows SET deleted_at = :deleted_at WHERE id = :id"
        ), {"deleted_at": expired_at, "id": workflow["id"]})
        connection.execute(text(
            "UPDATE presets SET deleted_at = :deleted_at WHERE id = :id"
        ), {"deleted_at": expired_at, "id": preset_id})

    barrier = Barrier(2)

    def purge_expired():
        with db_engine.begin() as connection:
            barrier.wait(timeout=3)
            removed = purge_trash(connection, now)
            lock_timeout = connection.execute(text("SHOW lock_timeout")).scalar_one()
            return removed, lock_timeout

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(purge_expired) for _ in range(2)]
        results = [future.result(timeout=20) for future in futures]

    assert sum(removed for removed, _ in results) == 2
    assert {lock_timeout for _, lock_timeout in results} == {"10s"}
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM object_shares WHERE object_type = 'preset' AND object_id = :id"
        ), {"id": preset_id}).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM workflows WHERE id = :id"), {
            "id": workflow["id"],
        }).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM presets WHERE id = :id"), {
            "id": preset_id,
        }).scalar_one() == 0



def test_admin_permanently_deletes_trashed_workflow_and_related_records(trash_client):
    client, _app, db_engine, _admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Endgültig löschen")
    assert client.delete(f"/api/v1/workflows/{workflow['id']}").status_code == 204
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('trash-asset', :workflow_id, 'Asset', 'done')"
        ), {"workflow_id": workflow["id"]})
        connection.execute(text(
            "INSERT INTO jobs (id, workflow_id, module_id, status) "
            "VALUES ('trash-job', :workflow_id, 'module', 'succeeded')"
        ), {"workflow_id": workflow["id"]})
        connection.execute(text(
            "INSERT INTO log_lines (workflow_id, job_id, level, text) "
            "VALUES (:workflow_id, 'trash-job', 'info', 'Log')"
        ), {"workflow_id": workflow["id"]})

    response = client.delete(f"/api/v1/trash/workflow/{workflow['id']}")

    assert response.status_code == 200, response.text
    assert response.json() == {"id": workflow["id"], "name": "Endgültig löschen"}
    with db_engine.connect() as connection:
        for table in ("workflows", "assets", "jobs", "log_lines"):
            assert connection.execute(
                text(f"SELECT COUNT(*) FROM {table} WHERE " + (
                    "id = :id" if table in {"workflows", "assets", "jobs"} else "workflow_id = :id"
                )), {"id": workflow["id"]}
            ).scalar_one() == 0
    assert workflow["id"] not in {item["id"] for item in client.get("/api/v1/trash").json()}


def test_admin_permanently_deletes_trashed_preset(trash_client):
    client, _app, db_engine, _admin, _ordinary_user = trash_client
    created = client.post("/api/v1/presets", json={
        "name": "Preset endgültig löschen", "module_type_id": "wait",
    })
    assert created.status_code == 201, created.text
    preset = created.json()
    assert client.delete(f"/api/v1/presets/{preset['id']}").status_code == 204

    response = client.delete(f"/api/v1/trash/preset/{preset['id']}")

    assert response.status_code == 200, response.text
    assert response.json() == {"id": preset["id"], "name": "Preset endgültig löschen"}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM presets WHERE id = :id"), {"id": preset["id"]}
        ).scalar_one() == 0
    assert preset["id"] not in {item["id"] for item in client.get("/api/v1/trash").json()}


def test_permanent_delete_rejects_active_workflow_without_deleting_it(trash_client):
    client, _app, db_engine, _admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Aktiv bleibt erhalten")
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow["id"]}
        )

    response = client.delete(f"/api/v1/trash/workflow/{workflow['id']}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Nicht mehr im Papierkorb"}
    with db_engine.connect() as connection:
        state = connection.execute(
            text("SELECT active, deleted_at FROM workflows WHERE id = :id"), {"id": workflow["id"]}
        ).one_or_none()
    assert state is not None
    assert state.active is True
    assert state.deleted_at is None


def test_permanent_delete_rejects_unknown_object_type(trash_client):
    client, _app, _db_engine, _admin, _ordinary_user = trash_client

    response = client.delete("/api/v1/trash/unknown/unknown-id")

    assert response.status_code == 404
    assert response.json() == {"detail": "Nicht mehr im Papierkorb"}


def test_non_admin_cannot_permanently_delete_trash(trash_client):
    client, app, db_engine, _admin, ordinary_user = trash_client
    workflow = _create_workflow(client, "Admin erforderlich")
    assert client.delete(f"/api/v1/workflows/{workflow['id']}").status_code == 204
    sign_in(app, ordinary_user)

    response = client.delete(f"/api/v1/trash/workflow/{workflow['id']}")

    assert response.status_code == 403
    assert response.json() == {"detail": "Nur für Admins"}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT deleted_at FROM workflows WHERE id = :id"), {"id": workflow["id"]}
        ).scalar_one() is not None


def test_permanent_delete_sets_bounded_lock_timeout(trash_client):
    from marathon.server.db.trash_writes import purge_trash_item

    _client, _app, db_engine, _admin, _ordinary_user = trash_client
    with db_engine.begin() as connection:
        assert purge_trash_item(connection, "workflow", "missing-id") is None
        lock_timeout = connection.execute(text("SHOW lock_timeout")).scalar_one()

    assert lock_timeout == "10s"


def test_permanent_delete_serializes_with_concurrent_restore(trash_client):
    from marathon.server.db.trash_writes import purge_trash_item, restore_workflow

    client, _app, db_engine, admin, _ordinary_user = trash_client
    workflow = _create_workflow(client, "Wiederherstellen während Löschen")
    assert client.delete(f"/api/v1/workflows/{workflow['id']}").status_code == 204
    restore_locked = Event()
    release_restore = Event()
    delete_started = Event()
    now = datetime.now(timezone.utc)

    def restore_and_hold_lock():
        with db_engine.begin() as connection:
            result = restore_workflow(connection, workflow["id"], admin, now)
            restore_locked.set()
            if not release_restore.wait(5):
                raise TimeoutError("Restore lock release timed out")
            return result

    def delete_trashed_workflow():
        with db_engine.begin() as connection:
            delete_started.set()
            return purge_trash_item(connection, "workflow", workflow["id"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        restore_future = executor.submit(restore_and_hold_lock)
        delete_future = None
        try:
            assert restore_locked.wait(5)
            delete_future = executor.submit(delete_trashed_workflow)
            assert delete_started.wait(2)
            assert not delete_future.done()
            Event().wait(0.1)
            assert not delete_future.done()
        finally:
            release_restore.set()
        assert restore_future.result(timeout=5) == {
            "id": workflow["id"], "name": "Wiederherstellen während Löschen",
        }
        assert delete_future is not None
        assert delete_future.result(timeout=5) is None

    with db_engine.connect() as connection:
        state = connection.execute(
            text("SELECT deleted_at FROM workflows WHERE id = :id"), {"id": workflow["id"]}
        ).scalar_one()
    assert state is None


def test_profile_trash_round_trip_and_purge(trash_client):
    """Verify profile trash entries, restoration conflicts, and permanent removal."""
    from marathon.server.db.profile_writes import (
        ProfileConflict, create_profile, delete_profile,
    )
    from marathon.server.db.trash_writes import (
        list_trash, purge_trash_item, restore_profile,
    )
    from marathon.modules import profile_kinds

    _client, _app, db_engine, admin, ordinary_user = trash_client
    values = {}
    for field in profile_kinds("transcode")["transcode"]["fields"]:
        current = values
        parts = field["key"].split(".")
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        if "default" in field:
            current[parts[-1]] = field["default"]

    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, has_input) "
            "VALUES ('transcode', 'Transcode', 'media', 'test', false) ON CONFLICT (id) DO NOTHING"
        ))
        profile = create_profile(
            connection, ordinary_user, module_type_id="transcode", kind="transcode",
            name="Papierkorb-Profil", values=values,
        )
        delete_profile(connection, ordinary_user, profile["id"])
        now = datetime.now(timezone.utc)
        item = next(entry for entry in list_trash(connection, now) if entry["id"] == profile["id"])
        assert item["type"] == "profile"
        assert item["owner"] == ordinary_user.email
        connection.execute(text(
            "INSERT INTO profiles (id, module_type_id, kind, name, owner_user_id, values) "
            "VALUES ('pf-abcdef123456', 'transcode', 'transcode', :name, :owner, CAST(:values AS jsonb))"
        ), {"name": profile["name"], "owner": ordinary_user.id, "values": json.dumps(values)})
        with pytest.raises(ProfileConflict, match="Name bereits vergeben: Papierkorb-Profil"):
            restore_profile(connection, profile["id"], admin, now)
        connection.execute(text("DELETE FROM profiles WHERE id = 'pf-abcdef123456'"))
        assert restore_profile(connection, profile["id"], admin, now) == {
            "id": profile["id"], "name": profile["name"],
        }
        delete_profile(connection, ordinary_user, profile["id"])
        assert purge_trash_item(connection, "profile", profile["id"]) == {
            "id": profile["id"], "name": profile["name"],
        }
        assert connection.execute(text(
            "SELECT count(*) FROM profile_revisions WHERE profile_id = :id"
        ), {"id": profile["id"]}).scalar_one() == 0
