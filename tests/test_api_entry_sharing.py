"""Owner-only preset and profile sharing and owner changes against isolated PostgreSQL."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from auth_helpers import create_users, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def sharing_api(db_engine):
    """Create an owned preset and profile plus independent recipients."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "first", "second")
    app = create_app(engine=db_engine, sync_catalog=True)
    with TestClient(app) as client:
        sign_in(app, users["admin"])
        preset = client.post("/api/v1/presets", json={
            "name": "Shared preset", "module_type_id": "wait", "settings": {"wait_s": 30},
        })
        assert preset.status_code == 201, preset.text
        server_preset = client.post("/api/v1/presets", json={
            "name": "Server preset", "module_type_id": "wait", "settings": {"wait_s": 10},
        })
        assert server_preset.status_code == 201, server_preset.text
        sign_in(app, users["owner"])
        profile = client.post("/api/v1/profiles", json={
            "name": "Shared profile", "module_type_id": "analyse", "kind": "digital_silence",
            "values": {"tool": "digital_silence", "threshold": "-60dB", "window": "1s"},
        })
        assert profile.status_code == 201, profile.text
        ids = {"preset": preset.json()["id"], "profile": profile.json()["id"], "server": server_preset.json()["id"]}
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE presets SET owner_user_id = :owner WHERE id = :id"),
                               {"owner": users["owner"].id, "id": ids["preset"]})
        yield app, client, db_engine, users, ids


@pytest.fixture(params=["preset", "profile"])
def sharing(request, sharing_api):
    """Run common sharing cases for each supported object type."""
    app, client, _, users, ids = sharing_api
    object_type = request.param
    path = f"/api/v1/access/{object_type}/{ids[object_type]}/shares"

    def get(actor):
        sign_in(app, users[actor])
        return client.get(path)

    def put(actor, *recipients, access="use"):
        sign_in(app, users[actor])
        return client.put(path, json={"shares": [
            {"user_id": users[name].id if name else None, "access": access} for name in recipients
        ]})

    return object_type, users, get, put


# FUNC
def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def _identity(user) -> dict:
    return {"id": user.id, "email": user.email, "display_name": user.display_name}


# TESTS
@pytest.mark.parametrize("actor", ["owner", "admin"])
def test_owner_and_admin_share_for_use(sharing, actor):
    object_type, users, get, put = sharing
    response = _ok(put(actor, None, "first"))
    expected = {"owner": _identity(users["owner"]), "shares": [
        {"user_id": None, "email": "", "display_name": "Alle", "access": "use"},
        {"user_id": users["first"].id, "email": users["first"].email,
         "display_name": users["first"].display_name, "access": "use"},
    ]}
    if object_type == "preset":
        expected["share_blocked"] = False
    assert response == expected
    assert _ok(get("owner")) == expected


def test_recipients_cannot_share_onward(sharing):
    object_type, _, get, put = sharing
    _ok(put("owner", "first"))
    detail = {"detail": "Keine Berechtigung für dieses Preset" if object_type == "preset" else "Keine Berechtigung für dieses Profil"}
    for response in (get("first"), put("first", "second")):
        assert (response.status_code, response.json()) == (403, detail)
    hidden = get("second")
    assert hidden.status_code == 404


def test_reshare_level_is_rejected(sharing):
    _, _, get, put = sharing
    before = _ok(get("owner"))
    response = put("owner", "first", access="reshare")
    assert (response.status_code, response.json()) == (422, {"detail": "Ungültige Freigabestufe: reshare"})
    assert _ok(get("owner")) == before


def test_blocked_preset_owner_can_read_but_not_write(sharing_api):
    app, client, engine, users, ids = sharing_api
    path = f"/api/v1/access/preset/{ids['preset']}/shares"
    with engine.begin() as connection:
        connection.execute(text("UPDATE presets SET share_blocked = true WHERE id = :id"), {"id": ids["preset"]})
    sign_in(app, users["owner"])
    assert _ok(client.get(path))["share_blocked"] is True
    payload = {"shares": [{"user_id": users["first"].id, "access": "use"}]}
    response = client.put(path, json=payload)
    assert (response.status_code, response.json()) == (403, {"detail": "Dieses Preset darf nicht geteilt werden"})
    sign_in(app, users["admin"])
    assert _ok(client.put(path, json=payload))["shares"][0]["user_id"] == users["first"].id


def test_share_lock_timeout_is_atomic(sharing_api):
    app, client, engine, users, ids = sharing_api
    sign_in(app, users["admin"])
    path = f"/api/v1/access/preset/{ids['preset']}/shares"
    before = _ok(client.get(path))

    def bound_test_query(connection):
        connection.exec_driver_sql("SET LOCAL statement_timeout = '7s'")

    with engine.begin() as blocker:
        blocker.execute(text("SELECT id FROM presets WHERE id = :id FOR UPDATE"), {"id": ids["preset"]})
        event.listen(engine, "begin", bound_test_query)
        try:
            response = client.put(path, json={"shares": [{"user_id": users["first"].id, "access": "use"}]})
        finally:
            event.remove(engine, "begin", bound_test_query)
    assert (response.status_code, response.json()) == (
        409, {"detail": "Die Freigaben werden gerade geändert. Versuche es erneut."},
    )
    assert _ok(client.get(path)) == before


@pytest.mark.parametrize("object_type", ["preset", "profile"])
def test_admin_moves_owner_and_new_owner_manages_shares(sharing_api, object_type):
    app, client, _, users, ids = sharing_api
    shares_path = f"/api/v1/access/{object_type}/{ids[object_type]}/shares"
    owner_path = f"/api/v1/access/{object_type}/{ids[object_type]}/owner"
    sign_in(app, users["owner"])
    _ok(client.put(shares_path, json={"shares": [{"user_id": users["first"].id, "access": "use"}]}))
    response = client.put(owner_path, json={"user_id": users["first"].id})
    assert (response.status_code, response.json()) == (403, {"detail": "Nur für Admins"})

    sign_in(app, users["admin"])
    moved = _ok(client.put(owner_path, json={"user_id": users["first"].id}))
    assert moved["owner"] == _identity(users["first"]) and moved["shares"] == []
    missing = client.put(owner_path, json={"user_id": None})
    assert (missing.status_code, missing.json()) == (422, {"detail": "Besitzer fehlt"})

    sign_in(app, users["first"])
    assert _ok(client.put(shares_path, json={"shares": [{"user_id": users["second"].id, "access": "use"}]}))["shares"]
    sign_in(app, users["owner"])
    assert client.get(shares_path).status_code == 404


def test_server_entries_keep_their_owner(sharing_api):
    app, client, _, users, ids = sharing_api
    sign_in(app, users["admin"])
    response = client.put(f"/api/v1/access/preset/{ids['server']}/owner", json={"user_id": users["first"].id})
    assert (response.status_code, response.json()) == (422, {"detail": "Dieser Besitzer kann nicht geändert werden"})
    assert _ok(client.get(f"/api/v1/access/preset/{ids['server']}/shares"))["owner"] is None


def test_deleting_a_user_removes_their_shares(sharing_api):
    app, client, _, users, ids = sharing_api
    path = f"/api/v1/access/profile/{ids['profile']}/shares"
    sign_in(app, users["owner"])
    _ok(client.put(path, json={"shares": [{"user_id": users["first"].id, "access": "use"}]}))
    sign_in(app, users["admin"])
    assert client.delete(f"/api/v1/users/{users['first'].id}").status_code == 204
    assert _ok(client.get(path))["shares"] == []


def test_workflow_shares_keep_response(sharing_api):
    app, client, _, users, _ = sharing_api
    sign_in(app, users["owner"])
    workflow = client.post("/api/v1/workflows", json={"name": "Workflow share control"})
    assert workflow.status_code == 201, workflow.text
    path = f"/api/v1/access/workflow/{workflow.json()['id']}/shares"
    expected = {"owner": _identity(users["owner"]), "shares": [
        {"user_id": None, "email": "", "display_name": "Alle", "access": "edit"},
    ]}
    assert _ok(client.put(path, json={"shares": [{"user_id": None, "access": "edit"}]})) == expected
    assert _ok(client.get(path)) == expected
