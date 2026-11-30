"""Regression tests for hiding trashed workflows and preventing new work."""

# IMPORTS
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from auth_helpers import create_test_user, sign_in
from marathon.modules import load_catalog
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.detail_queries import get_graph
import marathon.server.db.macro_updates as macro_updates
from marathon.server.db.macro_writes import ensure_standard_macros, list_macros
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.db.watch_writes import apply_scan, claim_due_modules, sync_watch_modules
from marathon.server.engine.tick import advance_assets, assign_jobs
from marathon.server.scheduler import run_schedule_tick


# CONFIG
now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)


# FIXTURES
@pytest.fixture
def trash_client(db_engine, tmp_path):
    """Provide an admin API client for a fresh migrated database."""
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO users (id, email, display_name, role) "
            "VALUES ('test-admin', 'admin@test.local', 'Test Admin', 'admin')"
        ))
    app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(app)
    with TestClient(app) as client:
        yield client, app, db_engine


# FUNC
def _create_workflow(client: TestClient, name: str) -> dict:
    response = client.post("/api/v1/workflows", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _trash_workflow(db_engine, workflow_id: str) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET deleted_at = :deleted_at WHERE id = :id"),
            {"deleted_at": now, "id": workflow_id},
        )


def _add_workflow_asset(db_engine, workflow_id: str, asset_id: str, status: str = "pending") -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO assets (id, workflow_id, name, status) VALUES (:id, :workflow_id, :name, :status)"),
            {"id": asset_id, "workflow_id": workflow_id, "name": asset_id, "status": status},
        )


# TESTS
def test_trashed_workflow_is_hidden_for_admin_and_owner(trash_client):
    client, app, db_engine = trash_client
    workflow = _create_workflow(client, "Papierkorb")
    _add_workflow_asset(db_engine, workflow["id"], "trashed-asset")
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "owner@trash.test")
        connection.execute(
            text("UPDATE workflows SET owner_user_id = :owner_id WHERE id = :id"),
            {"owner_id": owner.id, "id": workflow["id"]},
        )
    _trash_workflow(db_engine, workflow["id"])

    for user in (AuthUser("test-admin", "admin@test.local", "Test Admin", "admin", "test-session"), owner):
        sign_in(app, user)
        assert workflow["id"] not in {item["id"] for item in client.get("/api/v1/workflows").json()}
        dashboard = client.get("/api/v1/dashboard").json()
        assert workflow["id"] not in {item["id"] for item in dashboard["workflows"]}
        assert all(value == 0 for value in dashboard["totals"].values())
        assert client.get("/api/v1/assets", params={"workflow_id": workflow["id"]}).json() == []
        assert client.get(f"/api/v1/workflows/{workflow['id']}").status_code == 404
        assert client.get(f"/api/v1/workflows/{workflow['id']}/graph").status_code == 404
        assert client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": True}).status_code == 404


def test_deleted_workflow_name_is_reusable_and_reprocess_target_is_missing(trash_client):
    client, _app, db_engine = trash_client
    trashed = _create_workflow(client, "Wieder frei")
    _trash_workflow(db_engine, trashed["id"])
    replacement = client.post("/api/v1/workflows", json={"name": "Wieder frei"})
    assert replacement.status_code == 201, replacement.text

    source = _create_workflow(client, "Quelle")
    target = _create_workflow(client, "Ziel")
    _add_workflow_asset(db_engine, source["id"], "source-asset", "done")
    _trash_workflow(db_engine, target["id"])
    response = client.post(
        "/api/v1/assets/reprocess",
        json={"asset_ids": ["source-asset"], "target_workflow_id": target["id"]},
    )
    assert response.status_code == 404


def test_tick_and_scheduler_skip_trashed_workflow(db_engine, monkeypatch):
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Tick im Papierkorb", "")
        connection.execute(text(
            "UPDATE workflows SET active = true, schedule_every = 1, schedule_unit = 'hours', "
            "schedule_start = :start, next_run_at = :due, schedule_waiting = false, deleted_at = :deleted "
            "WHERE id = :id"
        ), {"start": now - timedelta(hours=3), "due": now - timedelta(minutes=1), "deleted": now, "id": workflow_id})
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) VALUES ('tick-asset', :id, 'Tick', 'pending')"
        ), {"id": workflow_id})

    with db_engine.begin() as connection:
        assert advance_assets(connection, now) == 0
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT status FROM assets WHERE id = 'tick-asset'")).scalar_one() == "pending"

    selected = []
    import marathon.server.engine.tick as tick_module

    monkeypatch.setattr(tick_module, "load_graph", lambda _connection, _workflow_id: object())
    monkeypatch.setattr(
        tick_module,
        "_assign_workflow_asset",
        lambda _connection, current_id, *_args: (selected.append(current_id) or False, 0),
    )
    with db_engine.begin() as connection:
        assert assign_jobs(connection, now, tick_module.EngineConfig()) == 0
    assert selected == []

    with db_engine.begin() as connection:
        assert run_schedule_tick(connection, now) == {"started": [], "waiting": []}
    with db_engine.connect() as connection:
        state = connection.execute(text(
            "SELECT schedule_waiting, next_run_at FROM workflows WHERE id = :id"
        ), {"id": workflow_id}).one()
    assert state.schedule_waiting is False
    assert state.next_run_at == now - timedelta(minutes=1)


def test_watchfolder_skips_deleted_workflow_and_stale_scan(db_engine):
    workflow_id = "watch-trashed"
    settings = {"path": "/tmp/watch-trashed", "include": "", "exclude": "", "wait_s": 5, "recursive": False}
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        connection.execute(text(
            "INSERT INTO workflows (id, name, active, current_version) VALUES (:id, :id, true, 1)"
        ), {"id": workflow_id})
        connection.execute(text(
            "INSERT INTO workflow_versions (workflow_id, version) VALUES (:id, 1)"
        ), {"id": workflow_id})
        connection.execute(text(
            "INSERT INTO workflow_modules (workflow_id, version, id, type_id, name, position_x, position_y, settings) "
            "VALUES (:id, 1, 'watch-module', 'watchfolder', 'Watchfolder', 0, 0, :settings)"
        ).bindparams(bindparam("settings", type_=JSONB())),
            {"id": workflow_id, "settings": settings})
        sync_watch_modules(connection, now)
        claim = claim_due_modules(connection, now)[0]

    _trash_workflow(db_engine, workflow_id)
    with db_engine.begin() as connection:
        assert apply_scan(connection, claim, {}, now) is None
        sync_watch_modules(connection, now + timedelta(seconds=1))
        assert claim_due_modules(connection, now + timedelta(seconds=10)) == []


def test_macro_usage_ignores_trashed_workflow(db_engine):
    admin = AuthUser("admin", "admin@trash.test", "Admin", "admin", "test-session")
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        ensure_standard_macros(connection)
        workflow_id = create_workflow(connection, "Makronutzung im Papierkorb", "")
        save_graph(connection, workflow_id, 1, [{
            "id": "copy", "type_id": "copy_file", "name": "Kopieren", "description": "",
            "position": {"x": 0, "y": 0}, "settings": {},
        }], [])
        connection.execute(text("UPDATE workflows SET deleted_at = :deleted WHERE id = :id"),
                           {"deleted": now, "id": workflow_id})
        macros = list_macros(connection, admin)
    copy_macro = next(macro for macro in macros if macro["id"] == "copy_file")
    assert copy_macro["usage"] == 0


def test_review_detail_query_hides_deleted_workflow(db_engine):
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Detail im Papierkorb", "")
        connection.execute(
            text("UPDATE workflows SET deleted_at = :deleted WHERE id = :id"),
            {"deleted": now, "id": workflow_id},
        )
        assert get_graph(connection, workflow_id, user=None) is None


def test_review_macro_upgrade_skips_stale_deleted_workflow(db_engine, monkeypatch):
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Makro-Update im Papierkorb", "")
        connection.execute(
            text("UPDATE workflows SET deleted_at = :deleted WHERE id = :id"),
            {"deleted": now, "id": workflow_id},
        )

    def unexpected_graph_load(*_args, **_kwargs):
        pytest.fail("a deleted workflow must not proceed to graph update")

    monkeypatch.setattr(macro_updates, "_workflow_graph", unexpected_graph_load)
    updated, skipped = macro_updates._update_one_workflow(
        db_engine,
        {"id": workflow_id, "name": "Makro-Update im Papierkorb"},
        "review-macro",
        2,
        {},
        "Review",
        AuthUser("admin", "admin@test.local", "Admin", "admin", "test-session"),
        False,
    )
    assert updated is None
    assert skipped["reason"] == "Workflow nicht gefunden"
