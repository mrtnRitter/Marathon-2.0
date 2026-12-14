"""Workflow create, update, delete, and duplicate API tests."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from time import monotonic, sleep

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from auth_helpers import create_test_user, sign_in

from marathon.server.api.workflows import ModuleInput
from marathon.server.db.trash_writes import purge_trash
from marathon.server.db.workflow_writes import WorkflowValidationError, create_workflow, update_workflow
from marathon.server.db import workflow_writes

from api_workflow_helpers import _insert_module_types, _module, api_client

def test_module_input_accepts_priolist_settings_without_database():
    settings = {"entries": [{"name": "Urgent", "metadata": {"rank": 1}}]}
    module = ModuleInput.model_validate({
        "id": "m-prio",
        "type_id": "priolist",
        "name": "Prioliste",
        "position": {"x": 0, "y": 0},
        "settings": settings,
    })
    assert module.settings == settings

def test_create_update_and_delete_workflow(api_client, locked_workflow):
    created = api_client.post(
        "/api/v1/workflows",
        json={"name": "  Alpha  ", "description": "  Beschreibung  "},
    )
    assert created.status_code == 201
    workflow = created.json()
    _, _, headers = locked_workflow(workflow=workflow)
    assert workflow["version"] == 1
    assert workflow["active"] is False
    assert workflow["id"].startswith("wf-")
    assert workflow["name"] == "Alpha"
    assert workflow["description"] == "Beschreibung"

    graph = api_client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert graph.status_code == 200
    assert graph.json()["modules"] == []
    assert graph.json()["connections"] == []

    updated = api_client.put(
        f"/api/v1/workflows/{workflow['id']}",
        json={"name": "Beta", "description": "Neue Beschreibung"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Beta"
    assert updated.json()["description"] == "Neue Beschreibung"
    assert "priority" not in updated.json()
    assert api_client.get(f"/api/v1/workflows/{workflow['id']}").json()["name"] == "Beta"

    deleted = api_client.delete(f"/api/v1/workflows/{workflow['id']}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert api_client.get(f"/api/v1/workflows/{workflow['id']}").status_code == 404
    repeated_delete = api_client.delete(f"/api/v1/workflows/{workflow['id']}")
    assert repeated_delete.status_code == 404
    assert repeated_delete.json()["detail"] == "Workflow nicht gefunden"
    trashed = api_client.get("/api/v1/trash")
    assert trashed.status_code == 200
    assert workflow["id"] in {item["id"] for item in trashed.json()}

def test_workflow_name_validation(api_client, locked_workflow):
    missing = api_client.post("/api/v1/workflows", json={"name": "   "})
    assert missing.status_code == 422
    assert missing.json()["detail"] == "Name fehlt"

    too_long = api_client.post("/api/v1/workflows", json={"name": "x" * 201})
    assert too_long.status_code == 422
    assert too_long.json()["detail"] == "Name ist zu lang (max. 200 Zeichen)"

    created = api_client.post("/api/v1/workflows", json={"name": "Alpha"})
    assert created.status_code == 201
    _, workflow, headers = locked_workflow(workflow=created.json())
    duplicate = api_client.post("/api/v1/workflows", json={"name": "ALPHA"})
    assert duplicate.status_code == 422
    assert duplicate.json()["detail"] == "Ein Workflow mit diesem Namen existiert bereits"

    same_name = api_client.put(
        f"/api/v1/workflows/{workflow['id']}",
        json={"name": "Alpha"},
        headers=headers,
    )
    assert same_name.status_code == 200
    assert same_name.json()["name"] == "Alpha"

def test_delete_cascades_assets_and_jobs(api_client, db_engine):
    workflow = api_client.post("/api/v1/workflows", json={"name": "Kaskade"}).json()
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO assets (id, workflow_id, name, status) "
                "VALUES ('asset-1', :workflow_id, 'Asset', 'pending')"
            ),
            {"workflow_id": workflow["id"]},
        )
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status) "
                "VALUES ('job-1', :workflow_id, 'm1', 'open')"
            ),
            {"workflow_id": workflow["id"]},
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES ('job-1', 'asset-1')")
        )

    deleted = api_client.delete(f"/api/v1/workflows/{workflow['id']}")
    assert deleted.status_code == 204
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :id"), {"id": workflow["id"]}
        ).scalar_one() == 1
        assert connection.execute(
            text("SELECT COUNT(*) FROM jobs WHERE workflow_id = :id"), {"id": workflow["id"]}
        ).scalar_one() == 1
        assert connection.execute(
            text("SELECT COUNT(*) FROM job_assets WHERE job_id = 'job-1'")
        ).scalar_one() == 1
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET deleted_at = now() - interval '31 days' WHERE id = :id"),
            {"id": workflow["id"]},
        )
        assert purge_trash(connection, datetime.now(timezone.utc)) == 1
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :id"), {"id": workflow["id"]}
        ).scalar_one() == 0
        assert connection.execute(
            text("SELECT COUNT(*) FROM jobs WHERE workflow_id = :id"), {"id": workflow["id"]}
        ).scalar_one() == 0
        assert connection.execute(
            text("SELECT COUNT(*) FROM job_assets WHERE job_id = 'job-1'")
        ).scalar_one() == 0

def test_unknown_workflow_returns_404(api_client):
    missing = {"name": "Test", "description": ""}
    put = api_client.put("/api/v1/workflows/nope", json=missing)
    assert put.status_code == 404
    assert put.json()["detail"] == "Workflow nicht gefunden"

    deleted = api_client.delete("/api/v1/workflows/nope")
    assert deleted.status_code == 404
    assert deleted.json()["detail"] == "Workflow nicht gefunden"

    graph = api_client.put(
        "/api/v1/workflows/nope/graph",
        json={"base_version": 1, "modules": [], "connections": []},
    )
    assert graph.status_code == 404
    assert graph.json()["detail"] == "Workflow nicht gefunden"

def test_concurrent_create_with_same_name_is_rejected(db_engine):
    first = db_engine.connect()
    tx = first.begin()
    result: dict[str, str] = {}

    def create_second_workflow() -> None:
        try:
            with db_engine.begin() as connection:
                create_workflow(connection, "parallel", "")
            result["result"] = "created"
        except WorkflowValidationError as exc:
            result["result"] = str(exc)

    thread = threading.Thread(target=create_second_workflow)
    try:
        create_workflow(first, "Parallel", "")
        thread.start()
        deadline = monotonic() + 5
        with db_engine.connect() as observer:
            while not observer.execute(text(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND NOT granted)"
            )).scalar_one():
                assert thread.is_alive() and monotonic() < deadline, "Zweiter Aufruf wartet nicht auf die Namenssperre"
                sleep(0.05)
        tx.commit()
        thread.join(timeout=10)
        assert not thread.is_alive()
        assert result.get("result") == "Ein Workflow mit diesem Namen existiert bereits"
        with db_engine.connect() as connection:
            workflow_count = connection.execute(
                text("SELECT COUNT(*) FROM workflows WHERE lower(name) = 'parallel'")
            ).scalar_one()
        assert workflow_count == 1
    finally:
        if tx.is_active:
            tx.rollback()
        first.close()
        if thread.ident is not None:
            thread.join(timeout=10)

def test_workflow_shared_flag_reflects_user_and_all_shares(api_client, db_engine):
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "workflow-owner@test.local")
        recipient = create_test_user(connection, "workflow-recipient@test.local")

    sign_in(api_client.app, owner)
    owned_private = api_client.post("/api/v1/workflows", json={"name": "Owned private"}).json()
    assert owned_private["shared"] is False

    sign_in(api_client.app)
    private = api_client.post("/api/v1/workflows", json={"name": "Private"}).json()
    direct = api_client.post("/api/v1/workflows", json={"name": "Direct share"}).json()
    everyone = api_client.post("/api/v1/workflows", json={"name": "All share"}).json()

    direct_share = api_client.put(
        f"/api/v1/access/workflow/{direct['id']}/shares",
        json={"shares": [{"user_id": recipient.id, "access": "view"}]},
    )
    all_share = api_client.put(
        f"/api/v1/access/workflow/{everyone['id']}/shares",
        json={"shares": [{"user_id": None, "access": "view"}]},
    )
    assert direct_share.status_code == 200
    assert all_share.status_code == 200

    listed = {workflow["id"]: workflow for workflow in api_client.get("/api/v1/workflows").json()}
    assert listed[private["id"]]["shared"] is False
    assert listed[owned_private["id"]]["shared"] is False
    assert listed[direct["id"]]["shared"] is True
    assert listed[everyone["id"]]["shared"] is True

    sign_in(api_client.app, recipient)
    recipient_list = {workflow["id"]: workflow for workflow in api_client.get("/api/v1/workflows").json()}
    assert recipient_list[direct["id"]]["shared"] is True
    assert recipient_list[everyone["id"]]["shared"] is True
    assert api_client.get(f"/api/v1/workflows/{everyone['id']}").json()["shared"] is True


def test_list_has_no_priority(api_client):
    created = api_client.post("/api/v1/workflows", json={"name": "Ohne Priorität"})
    assert created.status_code == 201

    response = api_client.get("/api/v1/workflows")

    assert response.status_code == 200
    assert all("priority" not in workflow for workflow in response.json())

def test_list_sorted_by_name_case_insensitive(api_client):
    for name in ("b-zwei", "A-eins", "c-drei"):
        response = api_client.post("/api/v1/workflows", json={"name": name})
        assert response.status_code == 201

    listed = api_client.get("/api/v1/workflows")

    assert [workflow["name"] for workflow in listed.json()] == ["A-eins", "b-zwei", "c-drei"]

def test_set_active_toggles(api_client):
    workflow = api_client.post("/api/v1/workflows", json={"name": "Aktiv"}).json()
    assert workflow["active"] is False

    enabled = api_client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": True})
    assert enabled.status_code == 200
    assert enabled.json()["active"] is True
    assert api_client.get(f"/api/v1/workflows/{workflow['id']}").json()["active"] is True

    disabled = api_client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": False})
    assert disabled.status_code == 200
    assert disabled.json()["active"] is False

def test_set_active_missing_returns_404(api_client):
    response = api_client.put("/api/v1/workflows/nope/active", json={"active": True})

    assert response.status_code == 404
    assert response.json()["detail"] == "Workflow nicht gefunden"

def test_set_active_rejects_non_bool(api_client):
    response = api_client.put("/api/v1/workflows/nope/active", json={"active": "maybe"})

    assert response.status_code == 422

def test_update_workflow_sets_timeout_before_row_lock(api_client, db_engine, monkeypatch):
    workflow_id = api_client.post("/api/v1/workflows", json={"name": "Locked", "description": ""}).json()["id"]
    holder = db_engine.connect()
    lock_transaction = holder.begin()
    holder.execute(text("SELECT id FROM workflows WHERE id = :id FOR UPDATE"), {"id": workflow_id})
    updater = db_engine.connect()
    updater.execute(text("SET lock_timeout = '4s'"))
    updater.commit()

    original_text = workflow_writes.text

    def use_short_test_timeout(statement, *args, **kwargs):
        if statement == "SET LOCAL lock_timeout = '10s'":
            statement = "SET LOCAL lock_timeout = '1s'"
        return original_text(statement, *args, **kwargs)

    monkeypatch.setattr(workflow_writes, "text", use_short_test_timeout)
    started = monotonic()
    try:
        with pytest.raises(DBAPIError):
            with updater.begin():
                update_workflow(updater, workflow_id, "Locked", "")
        elapsed = monotonic() - started
    finally:
        lock_transaction.rollback()
        holder.close()
        updater.close()

    assert elapsed < 3

def test_duplicate_workflow_copies_metadata_and_graph(api_client, db_engine, locked_workflow):
    _insert_module_types(db_engine)
    start = datetime.now(timezone.utc) + timedelta(days=2)
    created = api_client.post(
        "/api/v1/workflows",
        json={
            "name": "Alpha",
            "description": "Beschreibung",
            "schedule": {"every": 2, "unit": "hours", "start": start.isoformat()},
        },
    )
    assert created.status_code == 201
    source = created.json()
    _, _, headers = locked_workflow(workflow=source)
    graph_body = {
        "base_version": 1,
        "modules": [
            {
                "id": "m1",
                "type_id": "source",
                "name": "Quelle",
                "position": {"x": 10, "y": 20},
                "locked": True,
            },
            {
                "id": "m2",
                "type_id": "step",
                "name": "Schritt",
                "description": "Modulbeschreibung",
                "position": {"x": 30, "y": 40},
                "settings": {"duration_s": 5},
            },
        ],
        "connections": [
            {
                "source_module_id": "m1",
                "source_output_id": "success",
                "target_module_id": "m2",
            }
        ],
    }
    saved = api_client.put(
        f"/api/v1/workflows/{source['id']}/graph",
        json=graph_body,
        headers=headers,
    )
    assert saved.status_code == 200
    source_graph = saved.json()

    duplicated = api_client.post(f"/api/v1/workflows/{source['id']}/duplicate")

    assert duplicated.status_code == 201
    copy = duplicated.json()
    assert copy["name"] == "Alpha (Kopie)"
    assert copy["description"] == "Beschreibung"
    assert copy["active"] is False
    assert copy["version"] == 1
    assert {key: copy["schedule"][key] for key in ("every", "unit", "start")} == {
        key: source["schedule"][key] for key in ("every", "unit", "start")
    }
    copied_graph_response = api_client.get(f"/api/v1/workflows/{copy['id']}/graph")
    assert copied_graph_response.status_code == 200
    copied_graph = copied_graph_response.json()
    module_fields = ("id", "type_id", "name", "description", "position", "settings", "locked")
    assert [
        {key: module[key] for key in module_fields} for module in copied_graph["modules"]
    ] == [
        {key: module[key] for key in module_fields} for module in source_graph["modules"]
    ]
    connection_fields = ("source_module_id", "source_output_id", "target_module_id")
    assert [
        {key: item[key] for key in connection_fields} for item in copied_graph["connections"]
    ] == [
        {key: item[key] for key in connection_fields} for item in source_graph["connections"]
    ]
    source_after = api_client.get(f"/api/v1/workflows/{source['id']}").json()
    assert source_after["name"] == "Alpha"
    assert source_after["version"] == 2

def test_duplicate_workflow_numbers_copies(api_client):
    source = api_client.post("/api/v1/workflows", json={"name": "Alpha"}).json()

    first = api_client.post(f"/api/v1/workflows/{source['id']}/duplicate")
    second = api_client.post(f"/api/v1/workflows/{source['id']}/duplicate")

    assert first.status_code == 201
    assert first.json()["name"] == "Alpha (Kopie)"
    assert second.status_code == 201
    assert second.json()["name"] == "Alpha (Kopie 2)"

def test_duplicate_workflow_skips_taken_name_case_insensitive(api_client):
    source = api_client.post("/api/v1/workflows", json={"name": "Beta"}).json()
    taken = api_client.post("/api/v1/workflows", json={"name": "beta (kopie)"})
    assert taken.status_code == 201

    duplicated = api_client.post(f"/api/v1/workflows/{source['id']}/duplicate")

    assert duplicated.status_code == 201
    assert duplicated.json()["name"] == "Beta (Kopie 2)"

def test_duplicate_workflow_keeps_name_limit(api_client):
    source = api_client.post("/api/v1/workflows", json={"name": "x" * 200}).json()

    duplicated = api_client.post(f"/api/v1/workflows/{source['id']}/duplicate")

    assert duplicated.status_code == 201
    assert len(duplicated.json()["name"]) == 200
    assert duplicated.json()["name"].endswith(" (Kopie)")

def test_duplicate_active_workflow_gives_paused_copy_without_assets(api_client, db_engine):
    source = api_client.post("/api/v1/workflows", json={"name": "Aktiv"}).json()
    activated = api_client.put(f"/api/v1/workflows/{source['id']}/active", json={"active": True})
    assert activated.status_code == 200
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO assets (id, workflow_id, name, status) "
                "VALUES ('asset-source', :workflow_id, 'Asset', 'pending')"
            ),
            {"workflow_id": source["id"]},
        )

    duplicated = api_client.post(f"/api/v1/workflows/{source['id']}/duplicate")

    assert duplicated.status_code == 201
    copy = duplicated.json()
    assert copy["active"] is False
    assert all(count == 0 for count in copy["asset_counts"].values())
    with db_engine.connect() as connection:
        asset_count = connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :id"), {"id": copy["id"]}
        ).scalar_one()
    assert asset_count == 0

def test_duplicate_unknown_workflow_returns_404(api_client):
    response = api_client.post("/api/v1/workflows/wf-missing/duplicate")

    assert response.status_code == 404
    assert response.json()["detail"] == "Workflow nicht gefunden"
