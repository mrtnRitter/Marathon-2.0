"""Rule W: workflow recipients must be able to use every referenced preset and profile."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.server.app import create_app
from marathon.server.db.workflow_reach import unusable_entries


# FIXTURES
@pytest.fixture
def reach_api(db_engine):
    """A preset owned by "owner" and shared with "builder", who builds a workflow with it."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "builder", "guest", "third")
    app = create_app(engine=db_engine, sync_catalog=True)
    with TestClient(app) as client:
        sign_in(app, users["admin"])
        preset = client.post("/api/v1/presets", json={
            "name": "Reach preset", "module_type_id": "wait", "settings": {"wait_s": 30},
        })
        assert preset.status_code == 201, preset.text
        preset_id = preset.json()["id"]
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE presets SET owner_user_id = :owner WHERE id = :id"),
                               {"owner": users["owner"].id, "id": preset_id})
        _share_preset(app, client, users, preset_id, "builder")
        yield app, client, db_engine, users, preset_id


# FUNC
def _share_preset(app, client, users, preset_id, *names):
    sign_in(app, users["owner"])
    response = client.put(f"/api/v1/access/preset/{preset_id}/shares", json={"shares": [
        {"user_id": users[name].id, "access": "use"} for name in names
    ]})
    assert response.status_code == 200, response.text


def _workflow(app, client, users, name, preset_id=None):
    sign_in(app, users["builder"])
    created = client.post("/api/v1/workflows", json={"name": name})
    assert created.status_code == 201, created.text
    workflow = created.json()
    if preset_id is not None:
        assert _save_graph(client, workflow, preset_id).status_code == 200
    return workflow


_lock_headers: dict[str, dict[str, str]] = {}


def _save_graph(client, workflow, preset_id):
    graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph").json()
    headers = _lock_headers.get(workflow["id"]) or _lock_headers.setdefault(
        workflow["id"], edit_lock_headers(client, "workflow", workflow["id"]),
    )
    return client.put(f"/api/v1/workflows/{workflow['id']}/graph", headers=headers, json={
        "base_version": graph["version"], "connections": [], "modules": [{
            "id": "wait", "type_id": "wait", "name": "Warten", "position": {"x": 0, "y": 0},
            "settings": {"wait_s": 30, "_preset": {"id": preset_id, "revision": 1}},
        }],
    })


def _share_workflow(client, workflow, *shares):
    return client.put(f"/api/v1/access/workflow/{workflow['id']}/shares", json={"shares": list(shares)})


denied = {"detail": "Nicht für alle Empfänger freigegeben: Preset „Reach preset“"}


# TESTS
def test_workflow_shares_need_recipients_who_may_use_its_presets(reach_api):
    app, client, _, users, preset_id = reach_api
    workflow = _workflow(app, client, users, "Reach shares", preset_id)
    for share in ({"user_id": users["guest"].id, "access": "view"}, {"user_id": None, "access": "use"}):
        response = _share_workflow(client, workflow, share)
        assert (response.status_code, response.json()) == (422, denied)
    assert client.get(f"/api/v1/access/workflow/{workflow['id']}/shares").json()["shares"] == []

    _share_preset(app, client, users, preset_id, "builder", "guest")
    sign_in(app, users["builder"])
    assert _share_workflow(client, workflow, {"user_id": users["guest"].id, "access": "view"}).status_code == 200

    # Revoking preset access immediately removes the recipient's workflow share.
    _share_preset(app, client, users, preset_id, "builder")
    sign_in(app, users["builder"])
    re_share = _share_workflow(client, workflow, {"user_id": users["guest"].id, "access": "edit"})
    assert (re_share.status_code, re_share.json()) == (422, denied)
    assert client.get(f"/api/v1/access/workflow/{workflow['id']}/shares").json()["shares"] == []
    assert _save_graph(client, workflow, preset_id).status_code == 200


def test_graph_save_rejects_presets_new_to_shared_workflows(reach_api):
    app, client, _, users, preset_id = reach_api
    workflow = _workflow(app, client, users, "Reach graph")
    assert _share_workflow(client, workflow, {"user_id": users["third"].id, "access": "view"}).status_code == 200
    before = client.get(f"/api/v1/workflows/{workflow['id']}/graph").json()["version"]
    response = _save_graph(client, workflow, preset_id)
    assert (response.status_code, response.json()) == (422, denied)
    assert client.get(f"/api/v1/workflows/{workflow['id']}/graph").json()["version"] == before


def test_admin_owner_change_follows_rule_w(reach_api):
    app, client, _, users, preset_id = reach_api
    workflow = _workflow(app, client, users, "Reach owner", preset_id)
    sign_in(app, users["admin"])
    response = client.put(f"/api/v1/access/workflow/{workflow['id']}/owner", json={"user_id": users["third"].id})
    assert (response.status_code, response.json()) == (422, denied)
    owner = client.get(f"/api/v1/access/workflow/{workflow['id']}/shares").json()["owner"]
    assert owner["id"] == users["builder"].id


def test_duplicate_needs_edit_and_usable_entries(reach_api):
    app, client, _, users, preset_id = reach_api
    workflow = _workflow(app, client, users, "Reach copy", preset_id)
    _share_preset(app, client, users, preset_id, "builder", "guest")
    sign_in(app, users["builder"])
    assert _share_workflow(client, workflow, {"user_id": users["guest"].id, "access": "use"}).status_code == 200
    sign_in(app, users["guest"])
    response = client.post(f"/api/v1/workflows/{workflow['id']}/duplicate")
    assert (response.status_code, response.json()) == (403, {"detail": "Keine Berechtigung für diesen Workflow"})

    sign_in(app, users["builder"])
    assert _share_workflow(client, workflow, {"user_id": users["guest"].id, "access": "edit"}).status_code == 200
    _share_preset(app, client, users, preset_id, "builder")
    sign_in(app, users["builder"])
    shares = client.get(f"/api/v1/access/workflow/{workflow['id']}/shares").json()["shares"]
    assert all(share["user_id"] != users["guest"].id for share in shares)
    sign_in(app, users["guest"])
    response = client.post(f"/api/v1/workflows/{workflow['id']}/duplicate")
    assert (response.status_code, response.json()) == (404, {"detail": "Workflow nicht gefunden"})

    _share_preset(app, client, users, preset_id, "builder", "guest")
    sign_in(app, users["builder"])
    assert _share_workflow(client, workflow, {"user_id": users["guest"].id, "access": "edit"}).status_code == 200
    sign_in(app, users["guest"])
    assert client.post(f"/api/v1/workflows/{workflow['id']}/duplicate").status_code == 201


def test_unusable_entries_cover_profiles_admins_all_and_server_entries(reach_api):
    _, _, engine, users, preset_id = reach_api
    with engine.begin() as connection:
        connection.execute(text(
            'INSERT INTO profiles (id, module_type_id, kind, name, "values", owner_user_id) VALUES '
            "('reach-profile', 'analyse', 'digital_silence', 'Reach profile', '{}', :owner), "
            "('reach-server', 'analyse', 'digital_silence', 'Server profile', '{}', NULL)"
        ), {"owner": users["owner"].id})
        ids = {"preset": [preset_id], "profile": ["reach-profile", "reach-server"]}
        assert unusable_entries(connection, [users["admin"].id], ids) == []
        assert unusable_entries(connection, [users["owner"].id], ids) == ["Profil „Server profile“"]
        assert unusable_entries(connection, [users["builder"].id, None], ids) == [
            "Preset „Reach preset“", "Profil „Reach profile“", "Profil „Server profile“",
        ]
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) VALUES "
            "('profile', 'reach-server', NULL, 'use'), ('profile', 'reach-profile', :builder, 'use')"
        ), {"builder": users["builder"].id})
        assert unusable_entries(connection, [users["builder"].id], ids) == []
        assert unusable_entries(connection, [None], ids) == ["Preset „Reach preset“", "Profil „Reach profile“"]
