"""Batch sharing for presets and profiles."""

# IMPORTS
import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_users, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def batch_api(db_engine, db_config):
    """Create shared test objects and actors."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "first", "second", "third")

    app = create_app(engine=db_engine, sync_catalog=True)
    with TestClient(app) as client:
        sign_in(app, users["admin"])
        presets = []
        for name in ("Batch One", "Batch Two"):
            response = client.post("/api/v1/presets", json={
                "name": name, "module_type_id": "wait", "settings": {"wait_s": 30},
            })
            assert response.status_code == 201, response.text
            presets.append(response.json()["id"])

        sign_in(app, users["owner"])
        profile = client.post("/api/v1/profiles", json={
            "name": "Batch Profile", "module_type_id": "analyse", "kind": "digital_silence",
            "values": {"threshold": "-60dB", "min_active": "1%", "window": "1s"},
        })
        assert profile.status_code == 201, profile.text
        with db_engine.begin() as connection:
            connection.execute(
                text("UPDATE presets SET owner_user_id = :owner WHERE id = ANY(:ids)"),
                {"owner": users["owner"].id, "ids": presets},
            )
        yield app, client, db_engine, db_config, users, {
            "preset_one": presets[0], "preset_two": presets[1], "profile": profile.json()["id"],
        }


# FUNC
def _object(object_type: str, object_id: str) -> dict[str, str]:
    return {"object_type": object_type, "object_id": object_id}


def _batch(client, objects, set_shares=(), remove=()):
    return client.post("/api/v1/access/shares/batch", json={
        "objects": objects, "set": list(set_shares), "remove": list(remove),
    })


def _get(client, app, user, object_type, object_id):
    sign_in(app, user)
    return client.get(f"/api/v1/access/{object_type}/{object_id}/shares")


def _share_map(response_or_body):
    if isinstance(response_or_body, dict):
        body = response_or_body
    else:
        assert response_or_body.status_code == 200, response_or_body.text
        body = response_or_body.json()
    return {share["user_id"]: share["access"] for share in body["shares"]}


# TESTS
def test_batch_set_remove_and_change_level_preserves_untouched_shares(batch_api):
    app, client, _, _, users, ids = batch_api
    objects = [_object("preset", ids["preset_one"]), _object("preset", ids["preset_two"])]
    sign_in(app, users["owner"])
    for object_id in (ids["preset_one"], ids["preset_two"]):
        response = client.put(f"/api/v1/access/preset/{object_id}/shares", json={"shares": [
            {"user_id": users["second"].id, "access": "reshare"},
            {"user_id": None, "access": "use"},
        ]})
        assert response.status_code == 200, response.text

    sign_in(app, users["owner"])
    response = _batch(client, objects, [{"user_id": users["first"].id, "access": "use"}])
    assert response.status_code == 200, response.text
    assert len(response.json()["objects"]) == 2
    for result in response.json()["objects"]:
        grants = {share["user_id"]: share["access"] for share in result["shares"]}
        assert grants == {users["first"].id: "use", users["second"].id: "reshare", None: "use"}

    sign_in(app, users["owner"])
    changed = _batch(client, objects, [{"user_id": users["first"].id, "access": "reshare"}])
    assert changed.status_code == 200, changed.text
    assert all(_share_map(body)[users["first"].id] == "reshare" for body in changed.json()["objects"])

    sign_in(app, users["owner"])
    removed = _batch(client, objects, remove=[users["first"].id])
    assert removed.status_code == 200, removed.text
    for object_id in (ids["preset_one"], ids["preset_two"]):
        response = _get(client, app, users["owner"], "preset", object_id)
        assert _share_map(response) == {users["second"].id: "reshare", None: "use"}


def test_batch_mixes_presets_and_profiles_in_input_order(batch_api):
    app, client, _, _, users, ids = batch_api
    objects = [_object("profile", ids["profile"]), _object("preset", ids["preset_one"])]
    sign_in(app, users["owner"])
    response = client.put(f"/api/v1/access/profile/{ids['profile']}/shares", json={"shares": [
        {"user_id": users["second"].id, "access": "use"},
    ]})
    assert response.status_code == 200, response.text
    response = _batch(client, objects, [{"user_id": users["first"].id, "access": "use"}])
    assert response.status_code == 200, response.text
    results = response.json()["objects"]
    assert len(results) == 2
    assert _share_map(results[0]) == {users["second"].id: "use", users["first"].id: "use"}
    assert _share_map(results[1]) == {users["first"].id: "use"}


def test_batch_resharer_failure_rolls_back_other_objects(batch_api):
    app, client, _, _, users, ids = batch_api
    sign_in(app, users["owner"])
    for object_type, object_id, access in (
        ("preset", ids["preset_one"], "reshare"), ("profile", ids["profile"], "use"),
    ):
        response = client.put(f"/api/v1/access/{object_type}/{object_id}/shares", json={
            "shares": [{"user_id": users["first"].id, "access": access}],
        })
        assert response.status_code == 200, response.text
    before = {
        (object_type, object_id): _get(client, app, users["owner"], object_type, object_id).json()
        for object_type, object_id in (("preset", ids["preset_one"]), ("profile", ids["profile"]))
    }

    sign_in(app, users["first"])
    response = _batch(client, [
        _object("preset", ids["preset_one"]), _object("profile", ids["profile"]),
    ], [{"user_id": users["second"].id, "access": "use"}])
    assert response.status_code == 403
    assert response.json() == {"detail": "Keine Berechtigung für dieses Profil"}
    assert _get(client, app, users["owner"], "preset", ids["preset_one"]).json() == before[("preset", ids["preset_one"])]
    assert _get(client, app, users["owner"], "profile", ids["profile"]).json() == before[("profile", ids["profile"])]


def test_batch_resharer_does_not_change_foreign_grants(batch_api):
    app, client, _, _, users, ids = batch_api
    sign_in(app, users["owner"])
    response = client.put(f"/api/v1/access/preset/{ids['preset_one']}/shares", json={"shares": [
        {"user_id": users["first"].id, "access": "reshare"},
        {"user_id": users["second"].id, "access": "use"},
    ]})
    assert response.status_code == 200, response.text

    sign_in(app, users["first"])
    obj = [_object("preset", ids["preset_one"])]
    response = _batch(client, obj, [{"user_id": users["second"].id, "access": "reshare"}])
    assert response.status_code == 200, response.text
    assert response.json()["objects"][0]["shares"] == []
    response = _batch(client, obj, remove=[users["second"].id])
    assert response.status_code == 200, response.text
    assert response.json()["objects"][0]["shares"] == []

    owner_response = _get(client, app, users["owner"], "preset", ids["preset_one"])
    assert _share_map(owner_response) == {users["first"].id: "reshare", users["second"].id: "use"}
    rows = owner_response.json()["shares"]
    assert next(row for row in rows if row["user_id"] == users["second"].id)["granted_by"] is None


def test_batch_resharer_cannot_share_with_all(batch_api):
    app, client, _, _, users, ids = batch_api
    sign_in(app, users["owner"])
    response = client.put(f"/api/v1/access/preset/{ids['preset_one']}/shares", json={
        "shares": [{"user_id": users["first"].id, "access": "reshare"}],
    })
    assert response.status_code == 200, response.text
    before = _get(client, app, users["owner"], "preset", ids["preset_one"]).json()

    sign_in(app, users["first"])
    response = _batch(client, [_object("preset", ids["preset_one"])], [
        {"user_id": None, "access": "use"},
    ])
    assert (response.status_code, response.json()) == (422, {"detail": "Weitergabe nur an einzelne Nutzer"})
    assert _get(client, app, users["owner"], "preset", ids["preset_one"]).json() == before


@pytest.mark.parametrize("payload, detail", [
    ({"objects": [], "set": [], "remove": []}, "Ungültige Auswahl"),
    ({"objects": [_object("preset", "p"), _object("preset", "p")], "set": [], "remove": []}, "Ungültige Auswahl"),
    ({"objects": [_object("workflow", "w")], "set": [], "remove": []}, "Ungültige Auswahl"),
    ({"objects": [_object("preset", str(index)) for index in range(201)], "set": [], "remove": []}, "Ungültige Auswahl"),
    ({"objects": [_object("preset", "p")], "set": [
        {"user_id": "duplicate", "access": "use"}, {"user_id": "duplicate", "access": "reshare"},
    ], "remove": []}, "Nutzer doppelt: duplicate"),
    ({"objects": [_object("preset", "p")], "set": [{"user_id": "overlap", "access": "use"}], "remove": ["overlap"]},
     "Nutzer doppelt: overlap"),
    ({"objects": [_object("preset", "p")], "set": [], "remove": ["duplicate", "duplicate"]},
     "Nutzer doppelt: duplicate"),
    ({"objects": [_object("preset", "p")], "set": [{"user_id": "recipient", "access": "edit"}], "remove": []},
     "Ungültige Freigabestufe: edit"),
])
def test_batch_rejects_invalid_selection_before_writes(batch_api, payload, detail):
    app, client, _, _, users, ids = batch_api
    sign_in(app, users["owner"])
    before = _get(client, app, users["owner"], "preset", ids["preset_one"]).json()
    response = client.post("/api/v1/access/shares/batch", json=payload)
    assert (response.status_code, response.json()) == (422, {"detail": detail})
    assert _get(client, app, users["owner"], "preset", ids["preset_one"]).json() == before


def test_batch_lock_timeout_is_atomic(batch_api):
    app, client, engine, _, users, ids = batch_api
    objects = [_object("preset", ids["preset_one"]), _object("preset", ids["preset_two"])]
    before = [_get(client, app, users["owner"], "preset", object["object_id"]).json() for object in objects]

    with engine.begin() as blocker:
        blocker.execute(text("SELECT id FROM presets WHERE id = :id FOR UPDATE"), {"id": ids["preset_two"]})
        sign_in(app, users["owner"])
        response = _batch(client, objects, [{"user_id": users["first"].id, "access": "use"}])
    assert (response.status_code, response.json()) == (
        409, {"detail": "Die Freigaben werden gerade geändert. Versuche es erneut."},
    )
    assert [_get(client, app, users["owner"], "preset", object["object_id"]).json() for object in objects] == before


def test_batch_locks_objects_in_fixed_order(batch_api, monkeypatch):
    import marathon.server.api.access as access_api

    app, client, _, _, users, ids = batch_api
    objects = [_object("preset", ids["preset_two"]), _object("profile", ids["profile"]),
               _object("preset", ids["preset_one"])]
    original = access_api.prepare_resharing
    locked = []

    def track_lock(connection, user, object_type, object_id, **kwargs):
        locked.append((object_type, object_id))
        return original(connection, user, object_type, object_id, **kwargs)

    monkeypatch.setattr(access_api, "prepare_resharing", track_lock)
    sign_in(app, users["owner"])
    response = _batch(client, objects, [{"user_id": users["first"].id, "access": "use"}])
    assert response.status_code == 200, response.text
    assert locked == sorted((item["object_type"], item["object_id"]) for item in objects)


def test_batch_emits_one_object_shares_notification(batch_api):
    app, client, _, db_config, users, ids = batch_api
    config, password = db_config
    with psycopg.connect(
        host=config.host, port=config.port, dbname=config.name, user=config.user, password=password, autocommit=True,
    ) as listener:
        listener.execute("LISTEN marathon_changes")
        sign_in(app, users["owner"])
        response = _batch(client, [
            _object("preset", ids["preset_one"]), _object("preset", ids["preset_two"]),
        ], [{"user_id": users["first"].id, "access": "use"}])
        assert response.status_code == 200, response.text
        notifications = [notification.payload for notification in listener.notifies(timeout=1.0)]
    assert notifications == ["object_shares"]
