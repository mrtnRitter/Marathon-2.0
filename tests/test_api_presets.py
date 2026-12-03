"""Preset API integration tests backed by local PostgreSQL."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient

from auth_helpers import create_test_user, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.codes import create_admin_code
from marathon.server.auth.sessions import AuthUser


# FIXTURES
@pytest.fixture
def preset_api(db_engine):
    """Provide admin, owner, and guest sessions for preset API tests."""
    with db_engine.begin() as connection:
        admin = create_test_user(connection, "preset-admin@test.local", "admin")
        owner = create_test_user(connection, "preset-owner@test.local")
        guest = create_test_user(connection, "preset-guest@test.local")

    app = create_app(engine=db_engine)
    sign_in(app, admin)
    with TestClient(app) as client:
        yield app, client, db_engine, admin, owner, guest


def _as_user(app, user: AuthUser) -> None:
    app.dependency_overrides.clear()
    app.dependency_overrides[current_user] = lambda: user


# TESTS
def test_user_creates_private_preset(preset_api):
    app, client, _, admin, owner, guest = preset_api
    _as_user(app, owner)
    created = client.post("/api/v1/presets", json={"name": "  Private  ", "description": "  notes  "})
    assert created.status_code == 201, created.text
    preset = created.json()
    assert preset["id"].startswith("ps-") and len(preset["id"]) == 15
    int(preset["id"][3:], 16)
    assert preset["name"] == "Private"
    assert preset["description"] == "notes"
    assert preset["owner"] == {"id": owner.id, "email": owner.email, "display_name": ""}
    assert preset["updated_at"]
    assert [item["id"] for item in client.get("/api/v1/presets").json()["presets"]] == [preset["id"]]
    _as_user(app, guest)
    assert client.get("/api/v1/presets").json() == {"presets": []}
    _as_user(app, admin)
    listed = client.get("/api/v1/presets").json()["presets"]
    assert len(listed) == 1
    assert listed[0]["owner"] == preset["owner"]


def test_admin_preset_has_no_user_owner(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Admin preset"})
    assert created.status_code == 201, created.text
    assert created.json()["owner"] is None
    assert created.json()["description"] == ""


def test_preset_validation(preset_api):
    _, client, _, _, _, _ = preset_api
    invalid = [
        ({"name": ""}, "Name fehlt"),
        ({"name": "   "}, "Name fehlt"),
        ({"name": "x" * 101}, "Name ist zu lang (max. 100 Zeichen)"),
        ({"name": "Valid", "description": "x" * 2001}, "Beschreibung ist zu lang (max. 2000 Zeichen)"),
    ]
    for payload, detail in invalid:
        response = client.post("/api/v1/presets", json=payload)
        assert response.status_code == 422
        assert response.json() == {"detail": detail}
    assert client.get("/api/v1/presets").json() == {"presets": []}

    over_both_limits = client.post(
        "/api/v1/presets",
        json={"name": "x" * 101, "description": "x" * 2001},
    )
    assert over_both_limits.status_code == 422
    assert over_both_limits.json() == {"detail": "Name ist zu lang (max. 100 Zeichen)"}

    boundary = client.post(
        "/api/v1/presets",
        json={"name": "x" * 100, "description": "x" * 2000},
    )
    assert boundary.status_code == 201, boundary.text
    assert len(boundary.json()["name"]) == 100
    assert len(boundary.json()["description"]) == 2000


def test_presets_sorted_by_casefolded_name_and_id(preset_api):
    app, client, _, _, owner, _guest = preset_api
    _as_user(app, owner)
    created = [
        client.post("/api/v1/presets", json={"name": name}).json()
        for name in ("zeta", "Alpha", "ALPHA", "beta")
    ]
    all_presets = client.get("/api/v1/presets").json()["presets"]
    assert [(item["name"].casefold(), item["id"]) for item in all_presets] == sorted(
        (item["name"].casefold(), item["id"]) for item in created
    )


def test_presets_require_login(preset_api):
    app, client, _, _, _, _ = preset_api
    app.dependency_overrides.clear()
    assert client.get("/api/v1/presets").status_code == 401
    assert client.post("/api/v1/presets", json={"name": "Unauthenticated"}).status_code == 401


def test_emergency_admin_sees_all_private_presets(preset_api):
    app, client, db_engine, admin, owner, guest = preset_api
    _as_user(app, owner)
    owner_preset = client.post("/api/v1/presets", json={"name": "Owner preset"}).json()

    _as_user(app, guest)
    guest_preset = client.post("/api/v1/presets", json={"name": "Guest preset"}).json()
    assert [item["id"] for item in client.get("/api/v1/presets").json()["presets"]] == [guest_preset["id"]]

    _as_user(app, admin)
    assert {item["id"] for item in client.get("/api/v1/presets").json()["presets"]} == {
        owner_preset["id"], guest_preset["id"],
    }

    app.dependency_overrides.clear()
    with db_engine.begin() as connection:
        code = create_admin_code(connection, app.state.auth_config)
    login = client.post("https://testserver/api/v1/auth/admin-code", json={"code": code})
    assert login.status_code == 200
    assert login.json()["id"] == "emergency"
    presets = client.get("https://testserver/api/v1/presets")
    assert presets.status_code == 200
    assert {item["id"] for item in presets.json()["presets"]} == {
        owner_preset["id"], guest_preset["id"],
    }
