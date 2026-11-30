"""Preset API integration tests backed by local PostgreSQL."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient

from auth_helpers import create_test_user, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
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
    assert preset["access"] == "owner"
    assert preset["updated_at"]
    _as_user(app, guest)
    assert client.get("/api/v1/presets").json() == {"presets": []}
    _as_user(app, admin)
    listed = client.get("/api/v1/presets").json()["presets"]
    assert len(listed) == 1
    assert listed[0]["owner"] == preset["owner"]
    assert listed[0]["access"] == "owner"


def test_admin_preset_has_no_user_owner(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Admin preset"})
    assert created.status_code == 201, created.text
    assert created.json()["owner"] is None
    assert created.json()["access"] == "owner"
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


def test_presets_sorted_and_shared(preset_api):
    app, client, _, _, owner, guest = preset_api
    _as_user(app, owner)
    created = [
        client.post("/api/v1/presets", json={"name": name}).json()
        for name in ("zeta", "Alpha", "ALPHA", "beta")
    ]
    shared = next(item for item in created if item["name"] == "beta")
    response = client.put(
        f"/api/v1/access/preset/{shared['id']}/shares",
        json={"shares": [{"user_id": None, "access": "view"}]},
    )
    assert response.status_code == 200, response.text
    _as_user(app, guest)
    listed = client.get("/api/v1/presets")
    assert listed.status_code == 200, listed.text
    presets = listed.json()["presets"]
    assert [item["id"] for item in presets] == [shared["id"]]
    assert presets[0]["access"] == "view"
    _as_user(app, owner)
    all_presets = client.get("/api/v1/presets").json()["presets"]
    assert [(item["name"].casefold(), item["id"]) for item in all_presets] == sorted(
        (item["name"].casefold(), item["id"]) for item in created
    )


def test_preset_access_routes(preset_api):
    app, client, _, _, owner, guest = preset_api
    _as_user(app, owner)
    created = client.post("/api/v1/presets", json={"name": "Shared"}).json()
    _as_user(app, guest)
    hidden = client.get(f"/api/v1/access/preset/{created['id']}/shares")
    assert hidden.status_code == 404
    assert hidden.json() == {"detail": "Preset nicht gefunden"}
    _as_user(app, owner)
    response = client.put(
        f"/api/v1/access/preset/{created['id']}/shares",
        json={"shares": [{"user_id": guest.id, "access": "view"}]},
    )
    assert response.status_code == 200, response.text
    _as_user(app, guest)
    denied = client.get(f"/api/v1/access/preset/{created['id']}/shares")
    assert denied.status_code == 403
    assert denied.json() == {"detail": "Keine Berechtigung für dieses Preset"}
    missing = client.get("/api/v1/access/preset/not-a-preset/shares")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Preset nicht gefunden"}


def test_presets_require_login(preset_api):
    app, client, _, _, _, _ = preset_api
    app.dependency_overrides.clear()
    assert client.get("/api/v1/presets").status_code == 401
    assert client.post("/api/v1/presets", json={"name": "Unauthenticated"}).status_code == 401
