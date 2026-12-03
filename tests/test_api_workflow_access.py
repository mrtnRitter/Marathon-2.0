"""Workflow ownership, lock, and admin access API tests."""

from datetime import datetime, timezone

from auth_helpers import create_users, sign_in
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.trash_writes import purge_trash
from sqlalchemy import text

import pytest
from api_workflow_helpers import api_client

@pytest.fixture
def workflow_access_context(api_client, db_engine):
    """Provide a regular user alongside the workflow API client."""
    with db_engine.begin() as connection:
        users = create_users(connection, "workflow-member", "workflow-recipient")
    member = users["workflow-member"]
    recipient = users["workflow-recipient"]
    admin = AuthUser("test-admin", "admin@test.local", "Test Admin", "admin", "test-session")
    return api_client.app, api_client, db_engine, admin, member, recipient

def _share_workflow(client, workflow_id, user_id, access):
    response = client.put(
        f"/api/v1/access/workflow/{workflow_id}/shares",
        json={"shares": [{"user_id": user_id, "access": access}]},
    )
    assert response.status_code == 200, response.text

def _workflow_owner(db_engine, workflow_id):
    with db_engine.connect() as connection:
        return connection.execute(
            text("SELECT owner_user_id FROM workflows WHERE id = :id"), {"id": workflow_id}
        ).scalar_one()

def test_workflow_metadata_and_graph_require_the_current_edit_lock(workflow_access_context, locked_workflow):
    _, client, _, _, _, _ = workflow_access_context
    _, workflow, headers = locked_workflow("Lockpflicht")
    workflow_id = workflow["id"]
    metadata = {"name": "Lockpflicht neu", "description": ""}
    graph = {"base_version": 1, "modules": [], "connections": []}

    for path, body in ((f"/api/v1/workflows/{workflow_id}", metadata),
                       (f"/api/v1/workflows/{workflow_id}/graph", graph)):
        missing = client.put(path, json=body)
        assert missing.status_code == 409
        assert missing.json()["detail"] == "Bearbeitungssperre fehlt oder wurde aufgehoben. Bitte neu laden."
        wrong = client.put(path, json=body, headers={"X-Edit-Lock": "falscher-token"})
        assert wrong.status_code == 409
        assert wrong.json()["detail"] == "Bearbeitungssperre fehlt oder wurde aufgehoben. Bitte neu laden."

    assert client.put(f"/api/v1/workflows/{workflow_id}", json=metadata, headers=headers).status_code == 200
    graph["base_version"] = 1
    assert client.put(f"/api/v1/workflows/{workflow_id}/graph", json=graph, headers=headers).status_code == 200

def test_forced_lock_release_invalidates_workflow_save_token(workflow_access_context, locked_workflow):
    _, client, _, _, _, _ = workflow_access_context
    _, workflow, headers = locked_workflow("Sperre aufgehoben")
    released = client.delete(f"/api/v1/access/workflow/{workflow['id']}/lock?force=true")
    assert released.status_code == 204

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}",
        json={"name": "Darf nicht speichern", "description": ""},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Bearbeitungssperre fehlt oder wurde aufgehoben. Bitte neu laden."

def test_create_and_duplicate_assign_owner_by_actor_role(workflow_access_context):
    app, client, db_engine, admin, member, _ = workflow_access_context
    sign_in(app, member)
    created = client.post("/api/v1/workflows", json={"name": "Nutzerbesitz"})
    assert created.status_code == 201
    user_copy = client.post(f"/api/v1/workflows/{created.json()['id']}/duplicate")
    assert user_copy.status_code == 201
    assert _workflow_owner(db_engine, created.json()["id"]) == member.id
    assert _workflow_owner(db_engine, user_copy.json()["id"]) == member.id

    sign_in(app, admin)
    admin_created = client.post("/api/v1/workflows", json={"name": "Adminbesitz"})
    assert admin_created.status_code == 201
    admin_copy = client.post(f"/api/v1/workflows/{admin_created.json()['id']}/duplicate")
    assert admin_copy.status_code == 201
    assert _workflow_owner(db_engine, admin_created.json()["id"]) is None
    assert _workflow_owner(db_engine, admin_copy.json()["id"]) is None
    with db_engine.connect() as connection:
        for workflow_id in (created.json()["id"], user_copy.json()["id"], admin_created.json()["id"], admin_copy.json()["id"]):
            assert connection.execute(text(
                "SELECT COUNT(*) FROM object_shares WHERE object_type = 'workflow' AND object_id = :id"
            ), {"id": workflow_id}).scalar_one() == 0

def test_use_can_start_and_stop_but_view_cannot(workflow_access_context):
    app, client, _, _, member, _ = workflow_access_context
    workflow = client.post("/api/v1/workflows", json={"name": "Stufen"}).json()
    _share_workflow(client, workflow["id"], member.id, "use")
    sign_in(app, member)
    path = f"/api/v1/workflows/{workflow['id']}/active"
    assert client.put(path, json={"active": True}).status_code == 200
    assert client.put(path, json={"active": False}).status_code == 200

    sign_in(app, AuthUser("test-admin", "admin@test.local", "Test Admin", "admin", "test-session"))
    _share_workflow(client, workflow["id"], member.id, "view")
    sign_in(app, member)
    assert client.put(path, json={"active": True}).status_code == 403
    assert client.put(path, json={"active": False}).status_code == 403

def test_admin_intervention_events_and_delete_cleanup(workflow_access_context, locked_workflow):
    app, client, db_engine, admin, member, recipient = workflow_access_context
    sign_in(app, member)
    foreign = client.post("/api/v1/workflows", json={"name": "Fremd"}).json()
    sign_in(app, admin)
    _, _, headers = locked_workflow(workflow=foreign)
    edited = client.put(
        f"/api/v1/workflows/{foreign['id']}",
        json={"name": "Fremd bearbeitet", "description": ""},
        headers=headers,
    )
    assert edited.status_code == 200
    with db_engine.begin() as connection:
        events = connection.execute(text(
            "SELECT text FROM object_events WHERE object_type = 'workflow' AND object_id = :id ORDER BY id"
        ), {"id": foreign["id"]}).scalars().all()
    assert events == ["Bearbeitet"]

    own = client.post("/api/v1/workflows", json={"name": "Admin eigen"}).json()
    _, _, own_headers = locked_workflow(workflow=own)
    own_update = client.put(
        f"/api/v1/workflows/{own['id']}",
        json={"name": "Admin eigen neu", "description": ""},
        headers=own_headers,
    )
    assert own_update.status_code == 200
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM object_events WHERE object_type = 'workflow' AND object_id = :id"
        ), {"id": own["id"]}).scalar_one() == 0

    _share_workflow(client, foreign["id"], recipient.id, "view")
    assert client.delete(f"/api/v1/workflows/{foreign['id']}").status_code == 204
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM object_shares WHERE object_type = 'workflow' AND object_id = :id"
        ), {"id": foreign["id"]}).scalar_one() == 1
        assert connection.execute(text(
            "SELECT COUNT(*) FROM edit_locks WHERE object_type = 'workflow' AND object_id = :id"
        ), {"id": foreign["id"]}).scalar_one() == 0
        delete_event = connection.execute(text(
            "SELECT text FROM object_events WHERE object_type = 'workflow' AND object_id = :id ORDER BY id DESC LIMIT 1"
        ), {"id": foreign["id"]}).scalar_one()
    assert delete_event == "Gelöscht"
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET deleted_at = now() - interval '31 days' WHERE id = :id"),
            {"id": foreign["id"]},
        )
        assert purge_trash(connection, datetime.now(timezone.utc)) == 1
    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM object_shares WHERE object_type = 'workflow' AND object_id = :id"
        ), {"id": foreign["id"]}).scalar_one() == 0
