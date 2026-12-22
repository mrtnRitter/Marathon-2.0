"""Delegated preset and profile sharing against isolated PostgreSQL."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient
from psycopg.errors import DeadlockDetected
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

from auth_helpers import create_users, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def sharing_api(db_engine):
    """Create an owned preset and profile plus independent recipients."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "first", "second", "third", "fourth")
    app = create_app(engine=db_engine, sync_catalog=True)
    with TestClient(app) as client:
        sign_in(app, users["admin"])
        preset = client.post("/api/v1/presets", json={
            "name": "Reshare preset", "module_type_id": "wait", "settings": {"wait_s": 30},
        })
        assert preset.status_code == 201, preset.text
        sign_in(app, users["owner"])
        profile = client.post("/api/v1/profiles", json={
            "name": "Reshare profile", "module_type_id": "analyse", "kind": "digital_silence",
            "values": {"threshold": "-60dB", "min_active": "1%", "window": "1s"},
        })
        assert profile.status_code == 201, profile.text
        ids = {"preset": preset.json()["id"], "profile": profile.json()["id"]}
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

    def put(actor, *recipients, access="use", **options):
        sign_in(app, users[actor])
        shares = [{"user_id": users[name].id if name else None, "access": access} for name in recipients]
        return client.put(path, json={"shares": shares, **options})

    return object_type, users, get, put


# FUNC
def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def _grants(body: dict) -> dict:
    return {row["user_id"]: row["granted_by"] for row in body["shares"]}


def _identity(user) -> dict:
    return {"id": user.id, "email": user.email, "display_name": user.display_name}


# TESTS
@pytest.mark.parametrize("initial_recipient", ["first", None])
def test_reshare_from_individual_or_global_grant(sharing, initial_recipient):
    object_type, users, get, put = sharing
    managed = _ok(put("owner", initial_recipient, can_reshare=True))
    assert managed["can_manage"] is managed["can_reshare"] is True
    if object_type == "preset":
        assert managed["share_blocked"] is False
    else:
        assert "share_blocked" not in managed
    delegated = _ok(put("first", "second"))
    assert delegated["can_manage"] is False
    assert delegated["can_reshare"] is True
    assert _grants(delegated) == {users["second"].id: _identity(users["first"])}
    assert _ok(get("admin"))["can_manage"] is True


def test_resharer_only_sees_and_replaces_own_grants(sharing):
    _, users, get, put = sharing
    _ok(put("owner", "first", "second", can_reshare=True))
    _ok(put("first", "third"))
    _ok(put("second", "fourth"))
    assert _grants(_ok(get("first"))) == {users["third"].id: _identity(users["first"])}
    assert _ok(put("first"))["shares"] == []
    assert _grants(_ok(get("owner"))) == {
        users["first"].id: None, users["second"].id: None, users["fourth"].id: _identity(users["second"]),
    }


def test_resharer_cannot_grant_to_all(sharing):
    _, _, _, put = sharing
    _ok(put("owner", "first", can_reshare=True))
    response = put("first", None)
    assert (response.status_code, response.json()) == (422, {"detail": "Weitergabe nur an einzelne Nutzer"})


def test_resharer_can_only_grant_use(sharing):
    _, _, _, put = sharing
    _ok(put("owner", "first", can_reshare=True))
    response = put("first", "second", access="edit")
    assert (response.status_code, response.json()) == (422, {"detail": "Ungültige Freigabestufe: edit"})


def test_resharer_cannot_grant_to_owner(sharing):
    _, _, _, put = sharing
    _ok(put("owner", "first", can_reshare=True))
    response = put("first", "owner")
    assert (response.status_code, response.json()) == (422, {"detail": "Der Besitzer kann nicht freigegeben werden"})


def test_resharer_cannot_change_can_reshare(sharing):
    object_type, _, get, put = sharing
    _ok(put("owner", "first", can_reshare=True))
    response = put("first", "second", can_reshare=False)
    assert (response.status_code, response.json()) == (403, {"detail": _forbidden(object_type)})
    assert _ok(get("first"))["shares"] == []


def _forbidden(object_type):
    return f"Keine Berechtigung für dieses {'Preset' if object_type == 'preset' else 'Profil'}"


def test_hidden_or_not_allowed_to_reshare(sharing):
    object_type, _, get, put = sharing
    _ok(put("owner", "first"))
    for response in (get("second"), put("second")):
        label = "Preset" if object_type == "preset" else "Profil"
        assert (response.status_code, response.json()) == (404, {"detail": f"{label} nicht gefunden"})
    for response in (get("first"), put("first")):
        assert (response.status_code, response.json()) == (403, {"detail": _forbidden(object_type)})


def test_existing_grants_keep_provenance(sharing):
    _, users, get, put = sharing
    _ok(put("owner", "first", "second", can_reshare=True))
    _ok(put("first", "third"))
    assert _ok(put("second", "first", "third"))["shares"] == []
    expected = {users["first"].id: None, users["second"].id: None, users["third"].id: _identity(users["first"])}
    assert _grants(_ok(get("owner"))) == expected
    assert _grants(_ok(put("admin", "first", "second", "third", "fourth"))) == expected | {users["fourth"].id: None}


@pytest.mark.parametrize("disable", [False, True])
def test_reshare_revocation_cascades_two_levels(sharing, disable):
    _, users, get, put = sharing
    _ok(put("owner", "first", "fourth", can_reshare=True))
    _ok(put("first", "second"))
    _ok(put("second", "third"))
    remaining = ["first", "fourth"] if disable else ["fourth"]
    submitted = [*remaining, "second", "third"]
    options = {"can_reshare": False} if disable else {}
    assert _grants(_ok(put("owner", *submitted, **options))) == {users[name].id: None for name in remaining}
    assert get("third").status_code == 404


def test_mutual_reshares_expire_when_global_grant_is_removed(sharing):
    _, users, get, put = sharing
    _ok(put("owner", None, "fourth", can_reshare=True))
    _ok(put("first", "second"))
    _ok(put("second", "first"))
    surviving_grants = {users["fourth"].id: None}
    assert _grants(_ok(get("owner"))) == surviving_grants | {
        None: None, users["first"].id: _identity(users["second"]), users["second"].id: _identity(users["first"]),
    }
    assert _grants(_ok(put("owner", "first", "second", "fourth"))) == surviving_grants
    assert get("first").status_code == get("second").status_code == 404


def test_delete_user_revokes_reshare_descendants_on_all_objects(sharing_api):
    app, client, _, users, ids = sharing_api
    paths = [f"/api/v1/access/{object_type}/{object_id}/shares" for object_type, object_id in ids.items()]
    for path in paths:
        for actor, recipients in (("owner", ("first", "fourth")), ("first", ("second",)), ("second", ("third",))):
            sign_in(app, users[actor])
            shares = [{"user_id": users[name].id, "access": "use"} for name in recipients]
            options = {"can_reshare": True} if actor == "owner" else {}
            _ok(client.put(path, json={"shares": shares} | options))

    sign_in(app, users["admin"])
    response = client.delete(f"/api/v1/users/{users['first'].id}")
    assert response.status_code == 204, response.text
    assert [_grants(_ok(client.get(path))) for path in paths] == [{users["fourth"].id: None}] * len(paths)


def test_delete_user_rolls_back_if_affected_object_is_locked(sharing_api):
    app, client, engine, users, ids = sharing_api
    sign_in(app, users["admin"])
    path = f"/api/v1/access/profile/{ids['profile']}/shares"
    shares = [{"user_id": users["first"].id, "access": "use"}]
    before = _ok(client.put(path, json={"shares": shares, "can_reshare": True}))
    user_path = f"/api/v1/users/{users['first'].id}"

    def bound_test_query(connection):
        connection.exec_driver_sql("SET LOCAL statement_timeout = '7s'")

    with engine.begin() as blocker:
        blocker.execute(text("SELECT id FROM profiles WHERE id = :id FOR UPDATE"), {"id": ids["profile"]})
        event.listen(engine, "begin", bound_test_query)
        try:
            response = client.delete(user_path)
        finally:
            event.remove(engine, "begin", bound_test_query)
    assert response.status_code == 409, response.text
    assert response.json() == {"detail": "Die Freigaben werden gerade geändert. Versuche es erneut."}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM users WHERE id = :id"), {"id": users["first"].id}).scalar_one()
    assert _ok(client.get(path)) == before
    assert client.delete(user_path).status_code == 204
    assert _ok(client.get(path))["shares"] == []


def test_blocked_preset_owner_can_read_but_not_write(sharing_api):
    app, client, engine, users, ids = sharing_api
    path = f"/api/v1/access/preset/{ids['preset']}/shares"
    with engine.begin() as connection:
        connection.execute(text("UPDATE presets SET share_blocked = true WHERE id = :id"), {"id": ids["preset"]})
    sign_in(app, users["owner"])
    assert _ok(client.get(path))["share_blocked"] is True
    payload = {"shares": [{"user_id": users["first"].id, "access": "use"}]}
    for options in ({}, {"can_reshare": True}):
        response = client.put(path, json=payload | options)
        assert (response.status_code, response.json()) == (403, {"detail": "Dieses Preset darf nicht geteilt werden"})
    sign_in(app, users["admin"])
    assert _ok(client.put(path, json=payload | {"can_reshare": True}))["can_reshare"] is True


def test_profile_entry_can_share(sharing_api):
    app, client, _, users, ids = sharing_api
    shares_path = f"/api/v1/access/profile/{ids['profile']}/shares"
    profile_path = f"/api/v1/profiles/{ids['profile']}"
    shares = [{"user_id": users["first"].id, "access": "use"}]
    for actor in ("owner", "admin"):
        sign_in(app, users[actor])
        assert _ok(client.get(profile_path))["can_share"] is True
    for allowed in (False, True):
        sign_in(app, users["owner"])
        _ok(client.put(shares_path, json={"shares": shares, "can_reshare": allowed}))
        sign_in(app, users["first"])
        assert _ok(client.get(profile_path))["can_share"] is allowed


def test_reshare_lock_timeout_is_atomic(sharing_api):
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
            response = client.put(path, json={
                "shares": [{"user_id": users["first"].id, "access": "use"}], "can_reshare": True,
            })
        finally:
            event.remove(engine, "begin", bound_test_query)
    assert (response.status_code, response.json()) == (
        409, {"detail": "Die Freigaben werden gerade geändert. Versuche es erneut."},
    )
    assert _ok(client.get(path)) == before


def test_workflow_shares_ignore_can_reshare_and_keep_response(sharing_api):
    app, client, _, users, _ = sharing_api
    sign_in(app, users["owner"])
    workflow = client.post("/api/v1/workflows", json={"name": "Workflow share control"})
    assert workflow.status_code == 201, workflow.text
    path = f"/api/v1/access/workflow/{workflow.json()['id']}/shares"
    expected = {"owner": _identity(users["owner"]), "shares": [
        {"user_id": None, "email": "", "display_name": "Alle", "access": "edit"},
    ]}
    assert _ok(client.put(path, json={"shares": [{"user_id": None, "access": "edit"}], "can_reshare": True})) == expected
    assert _ok(client.get(path)) == expected


def test_three_level_chain_survives_with_root(sharing):
    _, users, get, put = sharing
    _ok(put("owner", "first", can_reshare=True))
    _ok(put("first", "second"))
    _ok(put("second", "third"))
    _ok(put("third", "fourth"))
    expected = {users["first"].id: None, users["second"].id: _identity(users["first"]),
                users["third"].id: _identity(users["second"]), users["fourth"].id: _identity(users["third"])}
    assert _grants(_ok(get("owner"))) == expected
    assert _grants(_ok(put("owner", "first", "second", "third", "fourth"))) == expected


def test_share_deadlock_rolls_back(sharing_api, monkeypatch):
    from marathon.server.api import access
    app, client, engine, users, ids = sharing_api
    sign_in(app, users["admin"])
    path = f"/api/v1/access/preset/{ids['preset']}/shares"
    before = _ok(client.get(path))
    original = access._put_resharing

    def deadlocked(*args, **kwargs):
        original(*args, **kwargs)
        raise OperationalError(None, None, DeadlockDetected())

    monkeypatch.setattr(access, "_put_resharing", deadlocked)
    response = client.put(path, json={"shares": [{"user_id": users["first"].id, "access": "use"}]})
    assert (response.status_code, response.json()) == (409, {"detail": "Die Freigaben werden gerade geändert. Versuche es erneut."})
    assert _ok(client.get(path)) == before


def test_delete_user_deadlock_rolls_back_and_db_exception_is_not_http(sharing_api, monkeypatch):
    from marathon.server.db import user_writes
    app, client, engine, users, ids = sharing_api
    sign_in(app, users["admin"])
    path = f"/api/v1/access/profile/{ids['profile']}/shares"
    before = _ok(client.put(path, json={"shares": [{"user_id": users["first"].id, "access": "use"}]}))
    original = user_writes._delete_user

    def deadlocked(connection, user_id):
        original(connection, user_id)
        raise OperationalError(None, None, DeadlockDetected())

    monkeypatch.setattr(user_writes, "_delete_user", deadlocked)
    with pytest.raises(user_writes.UserShareConflict):
        with engine.begin() as connection:
            user_writes.delete_user(connection, users["first"].id)
    response = client.delete(f"/api/v1/users/{users['first'].id}")
    assert (response.status_code, response.json()) == (409, {"detail": "Die Freigaben werden gerade geändert. Versuche es erneut."})
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM users WHERE id = :id"), {"id": users["first"].id}).scalar_one()
    assert _ok(client.get(path)) == before
