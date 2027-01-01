"""Ownership controls preset and profile derivation."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_users, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def derive_api(db_engine):
    """Provide shared presets and profiles for derivation-right tests."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "use")
    app = create_app(engine=db_engine, sync_catalog=True)
    sign_in(app, users["admin"])
    with TestClient(app) as client:
        preset_response = client.post("/api/v1/presets", json={
            "name": "Derivation base", "module_type_id": "wait", "settings": {"wait_s": 30},
        })
        assert preset_response.status_code == 201, preset_response.text
        with db_engine.begin() as connection:
            connection.execute(text("UPDATE presets SET owner_user_id = :owner WHERE id = :id"), {
                "owner": users["owner"].id, "id": preset_response.json()["id"],
            })
        sign_in(app, users["owner"])
        profile_response = client.post("/api/v1/profiles", json={
            "name": "Derivation profile", "module_type_id": "analyse", "kind": "digital_silence",
            "values": {"tool": "digital_silence", "threshold": "-60dB", "window": "1s"},
        })
        assert profile_response.status_code == 201, profile_response.text
        yield app, client, users, preset_response.json(), profile_response.json()


# TESTS
def test_preset_derivation_requires_ownership(derive_api):
    app, client, users, base, _ = derive_api
    sign_in(app, users["owner"])
    response = client.put(f"/api/v1/access/preset/{base['id']}/shares", json={"shares": [
        {"user_id": users["use"].id, "access": "use"},
    ]})
    assert response.status_code == 200, response.text

    sign_in(app, users["use"])
    entry = next(item for item in client.get("/api/v1/presets").json()["presets"] if item["id"] == base["id"])
    assert entry["can_derive"] is False and entry["can_share"] is False
    denied = client.post("/api/v1/presets", json={
        "name": "Denied child", "module_type_id": "wait", "base_preset_id": base["id"],
    })
    assert (denied.status_code, denied.json()) == (
        403, {"detail": "Aus diesem Preset darf kein neues Preset angelegt werden"},
    )

    sign_in(app, users["owner"])
    created = client.post("/api/v1/presets", json={
        "name": "Own child", "module_type_id": "wait", "base_preset_id": base["id"],
    })
    assert created.status_code == 201, created.text
    assert created.json()["share_blocked"] is False


def test_standard_preset_is_derivable_with_use_and_blocks_sharing(derive_api):
    app, client, users, _, _ = derive_api
    sign_in(app, users["admin"])
    standard = next(item for item in client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"]
                    if item["is_standard"])
    shares_path = f"/api/v1/access/preset/{standard['id']}/shares"
    shared = client.put(shares_path, json={"shares": [{"user_id": None, "access": "use"}]})
    assert shared.status_code == 200, shared.text

    sign_in(app, users["use"])
    entry = next(item for item in client.get("/api/v1/presets").json()["presets"] if item["id"] == standard["id"])
    assert entry["can_derive"] is True and entry["can_share"] is False
    created = client.post("/api/v1/presets", json={
        "name": "Standard child", "module_type_id": "wait", "base_preset_id": standard["id"],
    })
    assert created.status_code == 201, created.text
    assert created.json()["share_blocked"] is True


def test_profile_recipients_neither_derive_nor_share(derive_api):
    app, client, users, _, profile = derive_api
    shares_path = f"/api/v1/access/profile/{profile['id']}/shares"
    sign_in(app, users["owner"])
    response = client.put(shares_path, json={"shares": [{"user_id": users["use"].id, "access": "use"}]})
    assert response.status_code == 200, response.text

    sign_in(app, users["use"])
    entry = next(item for item in client.get("/api/v1/profiles").json()["profiles"] if item["id"] == profile["id"])
    assert entry["can_derive"] is False and entry["can_share"] is False
