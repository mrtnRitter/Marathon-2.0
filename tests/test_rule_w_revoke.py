"""Rule W cleanup after entry-share and owner changes."""

# IMPORTS
import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_test_user, create_users, edit_lock_headers, share_workflow, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def revoke_api(db_engine):
    """Provide an isolated database and sessions for share-revocation cases."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "a", "b", "d", "e", "f")
        users["admin_recipient"] = create_test_user(connection, "workflow-admin@test.local", "admin")
    app = create_app(engine=db_engine, sync_catalog=True)
    with TestClient(app) as client:
        sign_in(app, users["admin"])
        yield app, client, db_engine, users


# FUNC
def _create_preset(client, app, engine, admin, owner, name="P"):
    sign_in(app, admin)
    response = client.post("/api/v1/presets", json={
        "name": name,
        "module_type_id": "wait",
        "settings": {"wait_s": 30},
    })
    assert response.status_code == 201, response.text
    preset = response.json()
    with engine.begin() as connection:
        connection.execute(text("UPDATE presets SET owner_user_id = :owner_id WHERE id = :id"),
                           {"owner_id": owner.id, "id": preset["id"]})
    return preset


def _create_profile(client, app, user, name="Profile"):
    sign_in(app, user)
    response = client.post("/api/v1/profiles", json={
        "module_type_id": "analyse",
        "kind": "digital_silence",
        "name": name,
        "values": {"threshold": "-60dB", "min_active": "1%", "window": "1s"},
    })
    assert response.status_code == 201, response.text
    return response.json()


def _create_workflow(client, app, owner, name, entry_type, entry_id, creator=None):
    sign_in(app, creator or owner)
    created = client.post("/api/v1/workflows", json={"name": name})
    assert created.status_code == 201, created.text
    workflow = created.json()
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    if entry_type == "preset":
        module = {
            "id": "wait", "type_id": "wait", "name": "Wait",
            "position": {"x": 0, "y": 0},
            "settings": {"_preset": {"id": entry_id, "revision": 1}, "wait_s": 30},
        }
    else:
        module = {
            "id": "analyse", "type_id": "analyse", "name": "Analyse",
            "position": {"x": 0, "y": 0},
            "settings": {"plan": [{
                "id": "check_1", "tool": "digital_silence",
                "profile": {"id": entry_id, "revision": 1}, "must_fail": "Nein",
            }]},
        }
    graph = client.put(f"/api/v1/workflows/{workflow['id']}/graph", headers=headers, json={
        "base_version": workflow["version"], "modules": [module], "connections": [],
    })
    assert graph.status_code == 200, graph.text
    return workflow


def _share_entry(connection, object_type, object_id, user_id, access="use"):
    connection.execute(text(
        "INSERT INTO object_shares (object_type, object_id, user_id, access) "
        "VALUES (:object_type, :object_id, :user_id, :access)"
    ), {"object_type": object_type, "object_id": object_id, "user_id": user_id, "access": access})


def _workflow_shares(engine, workflow_id):
    with engine.begin() as connection:
        return connection.execute(text(
            "SELECT user_id, access FROM object_shares "
            "WHERE object_type = 'workflow' AND object_id = :workflow_id ORDER BY user_id NULLS FIRST"
        ), {"workflow_id": workflow_id}).mappings().all()


def _events(engine, workflow_id):
    with engine.begin() as connection:
        return connection.execute(text(
            "SELECT text FROM object_events WHERE object_type = 'workflow' AND object_id = :workflow_id ORDER BY id"
        ), {"workflow_id": workflow_id}).scalars().all()


def _event_actors(engine, workflow_id):
    with engine.begin() as connection:
        return connection.execute(text(
            "SELECT actor_user_id FROM object_events WHERE object_type = 'workflow' AND object_id = :workflow_id "
            "ORDER BY id"
        ), {"workflow_id": workflow_id}).scalars().all()


def _listen(db_config):
    config, password = db_config
    listener = psycopg.connect(
        host=config.host, port=config.port, dbname=config.name, user=config.user, password=password, autocommit=True,
    )
    listener.execute("LISTEN marathon_changes")
    return listener


# TESTS
def test_batch_revoke_removes_invalid_workflow_share_and_logs_once(revoke_api, db_config):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    workflow = _create_workflow(client, app, users["a"], "Workflow A", "preset", preset["id"])
    with engine.begin() as connection:
        _share_entry(connection, "preset", preset["id"], users["b"].id)
        share_workflow(connection, workflow["id"], users["b"].id, "edit")

    sign_in(app, users["a"])
    with _listen(db_config) as listener:
        response = client.post("/api/v1/access/shares/batch", json={
            "objects": [{"object_type": "preset", "object_id": preset["id"]}],
            "set": [], "remove": [users["b"].id],
        })
        notifications = [item.payload for item in listener.notifies(timeout=1.0)]

    assert response.status_code == 200, response.text
    assert _workflow_shares(engine, workflow["id"]) == []
    assert _events(engine, workflow["id"]) == ["Freigaben geändert"]
    assert _event_actors(engine, workflow["id"]) == [users["a"].id]
    assert notifications == ["object_shares"]


def test_batch_revoke_all_keeps_users_with_direct_access(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    workflow = _create_workflow(client, app, users["a"], "Workflow All", "preset", preset["id"])
    with engine.begin() as connection:
        _share_entry(connection, "preset", preset["id"], None)
        _share_entry(connection, "preset", preset["id"], users["d"].id)
        share_workflow(connection, workflow["id"], None, "edit")
        share_workflow(connection, workflow["id"], users["d"].id, "edit")

    sign_in(app, users["a"])
    response = client.post("/api/v1/access/shares/batch", json={
        "objects": [{"object_type": "preset", "object_id": preset["id"]}],
        "set": [], "remove": [None],
    })

    assert response.status_code == 200, response.text
    assert [(row["user_id"], row["access"]) for row in _workflow_shares(engine, workflow["id"])] == [(users["d"].id, "edit")]


def test_owner_change_removes_lost_owner_share_but_not_workflow_owner(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    with engine.begin() as connection:
        _share_entry(connection, "preset", preset["id"], users["f"].id)
    workflow = _create_workflow(client, app, users["f"], "Workflow X", "preset", preset["id"])
    owner_workflow = _create_workflow(client, app, users["a"], "Workflow W", "preset", preset["id"])
    with engine.begin() as connection:
        share_workflow(connection, workflow["id"], users["a"].id, "edit")

    sign_in(app, users["admin"])
    response = client.put(f"/api/v1/access/preset/{preset['id']}/owner", json={"user_id": users["e"].id})

    assert response.status_code == 200, response.text
    assert _workflow_shares(engine, workflow["id"]) == []
    assert _events(engine, workflow["id"]) == ["Freigaben geändert"]
    with engine.begin() as connection:
        assert connection.execute(text("SELECT owner_user_id FROM workflows WHERE id = :id"),
                                  {"id": owner_workflow["id"]}).scalar_one() == users["a"].id


def test_put_shares_revoke_removes_invalid_workflow_share(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    workflow = _create_workflow(client, app, users["a"], "Workflow PUT", "preset", preset["id"])
    with engine.begin() as connection:
        _share_entry(connection, "preset", preset["id"], users["b"].id)
        share_workflow(connection, workflow["id"], users["b"].id, "edit")

    sign_in(app, users["a"])
    response = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={"shares": []})

    assert response.status_code == 200, response.text
    assert _workflow_shares(engine, workflow["id"]) == []
    assert _events(engine, workflow["id"]) == ["Freigaben geändert"]


def test_impact_previews_share_removal_and_owner_change_without_writes(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    with engine.begin() as connection:
        _share_entry(connection, "preset", preset["id"], users["b"].id)
        _share_entry(connection, "preset", preset["id"], users["f"].id)
    workflow_b = _create_workflow(client, app, users["a"], "Impact B", "preset", preset["id"])
    workflow_a = _create_workflow(client, app, users["f"], "Impact A", "preset", preset["id"])
    with engine.begin() as connection:
        share_workflow(connection, workflow_b["id"], users["b"].id, "edit")
        share_workflow(connection, workflow_a["id"], users["a"].id, "edit")

    sign_in(app, users["a"])
    remove_preview = client.post("/api/v1/access/shares/impact", json={
        "objects": [{"object_type": "preset", "object_id": preset["id"]}],
        "set": [], "remove": [users["b"].id],
    })
    assert remove_preview.status_code == 200, remove_preview.text
    assert remove_preview.json() == {"workflow_shares": [{
        "workflow_id": workflow_b["id"], "workflow_name": "Impact B",
        "user_id": users["b"].id, "display_name": users["b"].email,
    }]}

    denied_owner_preview = client.post("/api/v1/access/shares/impact", json={
        "objects": [{"object_type": "preset", "object_id": preset["id"]}],
        "set": [], "remove": [], "owner_user_id": users["e"].id,
    })
    assert (denied_owner_preview.status_code, denied_owner_preview.json()) == (403, {"detail": "Nur für Admins"})

    sign_in(app, users["admin"])
    owner_preview = client.post("/api/v1/access/shares/impact", json={
        "objects": [{"object_type": "preset", "object_id": preset["id"]}],
        "set": [], "remove": [], "owner_user_id": users["e"].id,
    })
    assert owner_preview.status_code == 200, owner_preview.text
    assert owner_preview.json() == {"workflow_shares": [{
        "workflow_id": workflow_a["id"], "workflow_name": "Impact A",
        "user_id": users["a"].id, "display_name": users["a"].email,
    }]}
    with engine.begin() as connection:
        assert connection.execute(text("SELECT owner_user_id FROM presets WHERE id = :id"),
                                  {"id": preset["id"]}).scalar_one() == users["a"].id
        assert connection.execute(text("SELECT count(*) FROM object_events WHERE object_type = 'workflow'")).scalar_one() == 0
    assert len(_workflow_shares(engine, workflow_b["id"])) == 1
    assert len(_workflow_shares(engine, workflow_a["id"])) == 1


def test_admin_workflow_recipient_survives_preset_revoke(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    workflow = _create_workflow(client, app, users["a"], "Workflow Admin", "preset", preset["id"])
    with engine.begin() as connection:
        share_workflow(connection, workflow["id"], users["admin_recipient"].id, "edit")

    sign_in(app, users["a"])
    response = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={"shares": []})

    assert response.status_code == 200, response.text
    assert [(row["user_id"], row["access"]) for row in _workflow_shares(engine, workflow["id"])] == [
        (users["admin_recipient"].id, "edit"),
    ]


def test_server_owned_profile_is_ownerless_and_owner_change_is_rejected(revoke_api):
    app, client, engine, users = revoke_api
    profile = _create_profile(client, app, users["a"])
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Server', 'admin') "
            "ON CONFLICT (id) DO UPDATE SET display_name = 'Server', role = 'admin'"
        ))
        connection.execute(text("UPDATE profiles SET owner_user_id = 'emergency' WHERE id = :id"),
                           {"id": profile["id"]})

    sign_in(app, users["admin"])
    shares = client.get(f"/api/v1/access/profile/{profile['id']}/shares")
    assert shares.status_code == 200, shares.text
    assert shares.json()["owner"] is None
    batch = client.post("/api/v1/access/shares/batch", json={
        "objects": [{"object_type": "profile", "object_id": profile["id"]}],
        "set": [], "remove": [],
    })
    assert batch.status_code == 200, batch.text
    assert batch.json()["objects"][0]["owner"] is None
    preview = client.post("/api/v1/access/shares/impact", json={
        "objects": [{"object_type": "profile", "object_id": profile["id"]}],
        "set": [], "remove": [], "owner_user_id": users["e"].id,
    })
    assert (preview.status_code, preview.json()) == (422, {"detail": "Dieser Besitzer kann nicht geändert werden"})
    changed = client.put(f"/api/v1/access/profile/{profile['id']}/owner", json={"user_id": users["e"].id})
    assert (changed.status_code, changed.json()) == (422, {"detail": "Dieser Besitzer kann nicht geändert werden"})
    null_owner = client.put(f"/api/v1/access/profile/{profile['id']}/owner", json={"user_id": None})
    assert (null_owner.status_code, null_owner.json()) == (
        422, {"detail": "Dieser Besitzer kann nicht geändert werden"},
    )
    with engine.begin() as connection:
        assert connection.execute(text("SELECT owner_user_id FROM profiles WHERE id = :id"),
                                  {"id": profile["id"]}).scalar_one() == "emergency"


def test_profile_share_revocation_removes_invalid_workflow_share(revoke_api):
    app, client, engine, users = revoke_api
    profile = _create_profile(client, app, users["a"])
    workflow = _create_workflow(client, app, users["admin"], "Profile Workflow", "profile", profile["id"])
    with engine.begin() as connection:
        _share_entry(connection, "profile", profile["id"], users["b"].id)
        share_workflow(connection, workflow["id"], users["b"].id, "edit")

    sign_in(app, users["a"])
    response = client.put(f"/api/v1/access/profile/{profile['id']}/shares", json={"shares": []})

    assert response.status_code == 200, response.text
    assert _workflow_shares(engine, workflow["id"]) == []
    assert _events(engine, workflow["id"]) == ["Freigaben geändert"]


def test_one_workflow_gets_one_event_when_multiple_shares_are_revoked(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    workflow = _create_workflow(client, app, users["a"], "Workflow Multi", "preset", preset["id"])
    with engine.begin() as connection:
        share_workflow(connection, workflow["id"], users["b"].id, "edit")
        share_workflow(connection, workflow["id"], users["d"].id, "edit")

    sign_in(app, users["a"])
    response = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={"shares": []})

    assert response.status_code == 200, response.text
    assert _workflow_shares(engine, workflow["id"]) == []
    assert _events(engine, workflow["id"]) == ["Freigaben geändert"]


def test_impact_obeys_the_five_second_entry_lock(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    sign_in(app, users["a"])
    blocker = engine.connect()
    transaction = blocker.begin()
    try:
        blocker.execute(text("SELECT id FROM presets WHERE id = :id FOR UPDATE"), {"id": preset["id"]})
        response = client.post("/api/v1/access/shares/impact", json={
            "objects": [{"object_type": "preset", "object_id": preset["id"]}],
            "set": [], "remove": [users["b"].id],
        })
    finally:
        transaction.rollback()
        blocker.close()

    assert (response.status_code, response.json()) == (409, {
        "detail": "Die Freigaben werden gerade geändert. Versuche es erneut.",
    })


def test_impact_sorts_workflows_all_first_and_users_by_display_name(revoke_api):
    app, client, engine, users = revoke_api
    preset = _create_preset(client, app, engine, users["admin"], users["a"])
    alpha = _create_workflow(client, app, users["a"], "Alpha", "preset", preset["id"])
    zeta = _create_workflow(client, app, users["a"], "zeta", "preset", preset["id"])
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE users SET display_name = CASE id WHEN :b_id THEN 'zOE' WHEN :d_id THEN 'ALIce' END "
            "WHERE id IN (:b_id, :d_id)"
        ), {"b_id": users["b"].id, "d_id": users["d"].id})
        _share_entry(connection, "preset", preset["id"], None)
        _share_entry(connection, "preset", preset["id"], users["b"].id)
        _share_entry(connection, "preset", preset["id"], users["d"].id)
        for workflow in (alpha, zeta):
            share_workflow(connection, workflow["id"], None, "edit")
            share_workflow(connection, workflow["id"], users["b"].id, "edit")
            share_workflow(connection, workflow["id"], users["d"].id, "edit")

    sign_in(app, users["a"])
    response = client.post("/api/v1/access/shares/impact", json={
        "objects": [{"object_type": "preset", "object_id": preset["id"]}],
        "set": [], "remove": [None, users["b"].id, users["d"].id],
    })

    assert response.status_code == 200, response.text
    assert response.json() == {"workflow_shares": [
        {"workflow_id": alpha["id"], "workflow_name": "Alpha", "user_id": None, "display_name": "Alle"},
        {"workflow_id": alpha["id"], "workflow_name": "Alpha", "user_id": users["d"].id, "display_name": "ALIce"},
        {"workflow_id": alpha["id"], "workflow_name": "Alpha", "user_id": users["b"].id, "display_name": "zOE"},
        {"workflow_id": zeta["id"], "workflow_name": "zeta", "user_id": None, "display_name": "Alle"},
        {"workflow_id": zeta["id"], "workflow_name": "zeta", "user_id": users["d"].id, "display_name": "ALIce"},
        {"workflow_id": zeta["id"], "workflow_name": "zeta", "user_id": users["b"].id, "display_name": "zOE"},
    ]}
    with engine.begin() as connection:
        assert connection.execute(text("SELECT count(*) FROM object_shares WHERE object_type = 'preset' AND object_id = :id"),
                                  {"id": preset["id"]}).scalar_one() == 3
    for workflow in (alpha, zeta):
        assert len(_workflow_shares(engine, workflow["id"])) == 3
