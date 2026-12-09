"""Preset API integration tests backed by local PostgreSQL."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient

from sqlalchemy import text

from auth_helpers import create_users, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.codes import create_admin_code
from marathon.server.auth.sessions import AuthUser


# FIXTURES
@pytest.fixture
def preset_api(db_engine):
    """Provide admin, owner, and guest sessions for preset API tests."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "guest", email_domain="preset-test.local")
    admin, owner, guest = (users[name] for name in ("admin", "owner", "guest"))

    app = create_app(engine=db_engine, sync_catalog=True)
    sign_in(app, admin)
    with TestClient(app) as client:
        yield app, client, db_engine, admin, owner, guest


def _as_user(app, user: AuthUser) -> None:
    app.dependency_overrides.clear()
    app.dependency_overrides[current_user] = lambda: user


def _without_standard_presets(db_engine, presets: list[dict]) -> list[dict]:
    """Exclude standard presets from assertions about user-created presets."""
    with db_engine.connect() as connection:
        standard_ids = set(connection.execute(text(
            "SELECT id FROM presets WHERE is_standard"
        )).scalars())
    return [preset for preset in presets if preset["id"] not in standard_ids]


# TESTS
def test_user_creates_private_preset(preset_api):
    app, client, db_engine, admin, owner, guest = preset_api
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
    listed = _without_standard_presets(db_engine, client.get("/api/v1/presets").json()["presets"])
    assert len(listed) == 1
    assert listed[0]["owner"] == preset["owner"]


def test_admin_preset_has_no_user_owner(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Admin preset"})
    assert created.status_code == 201, created.text
    assert created.json()["owner"] is None
    assert created.json()["description"] == ""


def test_preset_validation(preset_api):
    _, client, db_engine, _, _, _ = preset_api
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
    assert not _without_standard_presets(db_engine, client.get("/api/v1/presets").json()["presets"])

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
    visible = _without_standard_presets(db_engine, client.get("/api/v1/presets").json()["presets"])
    assert {item["id"] for item in visible} == {owner_preset["id"], guest_preset["id"]}

    app.dependency_overrides.clear()
    with db_engine.begin() as connection:
        code = create_admin_code(connection, app.state.auth_config)
    login = client.post("https://testserver/api/v1/auth/admin-code", json={"code": code})
    assert login.status_code == 200
    assert login.json()["id"] == "emergency"
    presets = client.get("https://testserver/api/v1/presets")
    assert presets.status_code == 200
    private_presets = _without_standard_presets(db_engine, presets.json()["presets"])
    assert {item["id"] for item in private_presets} == {owner_preset["id"], guest_preset["id"]}


def test_preset_creation_with_module_defaults_and_without_module(preset_api):
    app, client, _, admin, owner, _guest = preset_api
    _as_user(app, owner)
    with_module = client.post("/api/v1/presets", json={
        "name": "Wait preset", "module_type_id": "wait", "settings": {"wait_s": 120},
    })
    assert with_module.status_code == 201, with_module.text
    preset = with_module.json()
    assert preset["module_type_id"] == "wait"
    assert preset["module_type_name"] == "Warten"
    assert preset["revision"] == 1
    assert preset["settings"] == {"wait_s": 120}
    assert preset["locked_keys"] == []

    without_module = client.post("/api/v1/presets", json={"name": "Legacy preset"})
    assert without_module.status_code == 201, without_module.text
    assert without_module.json()["module_type_id"] is None
    assert without_module.json()["module_type_name"] is None
    assert without_module.json()["revision"] == 1
    assert without_module.json()["settings"] == {}
    assert without_module.json()["locked_keys"] == []


def test_preset_api_validation_contract(preset_api):
    app, client, _, admin, owner, _guest = preset_api
    _as_user(app, owner)
    created = client.post("/api/v1/presets", json={"name": "Validation", "module_type_id": "wait"})
    assert created.status_code == 201, created.text
    preset_id = created.json()["id"]
    invalid_creates = [
        ({"name": " "}, "Name fehlt"),
        ({"name": "x" * 101}, "Name ist zu lang (max. 100 Zeichen)"),
        ({"name": "Valid", "description": "x" * 2001}, "Beschreibung ist zu lang (max. 2000 Zeichen)"),
        ({"name": "Unknown module", "module_type_id": "missing"}, "Unbekannter Baustein: missing"),
        ({"name": "No module settings", "settings": {"x": 1}}, "Einstellungen brauchen einen Baustein"),
        ({"name": "Unknown setting", "module_type_id": "wait", "settings": {"missing": 1}}, "Unbekannte Einstellung: missing"),
        ({"name": "Reserved setting", "module_type_id": "wait", "settings": {"_preset": {}}}, "Unbekannte Einstellung: _preset"),
        ({"name": "Bad wait", "module_type_id": "wait", "settings": {"wait_s": 0}}, "Dauer: Mindestens 1 s"),
        ({"name": "No module locks", "locked_keys": ["x"]}, "Einstellungen brauchen einen Baustein"),
        ({"name": "Unknown locked setting", "module_type_id": "wait", "locked_keys": ["x"]}, "Unbekannte Einstellung: x"),
    ]
    for payload, detail in invalid_creates:
        response = client.post("/api/v1/presets", json=payload)
        assert response.status_code == 422, response.text
        assert response.json() == {"detail": detail}

    invalid_updates = [
        ("missing", {"name": "Valid", "description": "", "settings": {}, "locked_keys": []}, 404, "Preset nicht gefunden"),
        (preset_id, {"name": " ", "description": "", "settings": {}, "locked_keys": []}, 422, "Name fehlt"),
        (preset_id, {"name": "Valid", "description": "x" * 2001, "settings": {}, "locked_keys": []}, 422, "Beschreibung ist zu lang (max. 2000 Zeichen)"),
        (preset_id, {"name": "Valid", "description": "", "settings": {"wait_s": 0}, "locked_keys": []}, 422, "Dauer: Mindestens 1 s"),
        (preset_id, {"name": "Valid", "description": "", "settings": {"missing": 1}, "locked_keys": []}, 422, "Unbekannte Einstellung: missing"),
        (preset_id, {"name": "Valid", "description": "", "settings": {}, "locked_keys": ["missing"]}, 422, "Unbekannte Einstellung: missing"),
        (preset_id, {"name": "Valid", "description": "", "settings": {}, "locked_keys": [], "module_type_id": "missing"}, 422, "Unbekannter Baustein: missing"),
        (preset_id, {"name": "Valid", "description": "", "settings": {}, "locked_keys": [], "module_type_id": "transcode"}, 422, "Baustein eines Presets lässt sich nicht ändern"),
    ]
    for preset_key, payload, status_code, detail in invalid_updates:
        response = client.put(f"/api/v1/presets/{preset_key}", json=payload)
        assert response.status_code == status_code, response.text
        assert response.json() == {"detail": detail}

    missing_revision = client.get(f"/api/v1/presets/{preset_id}/revisions/99")
    assert missing_revision.status_code == 404
    assert missing_revision.json() == {"detail": "Preset-Stand nicht gefunden"}
    missing_preset = client.get("/api/v1/presets/missing/revisions/1")
    assert missing_preset.status_code == 404
    assert missing_preset.json() == {"detail": "Preset nicht gefunden"}


def test_filtered_presets_are_shared_by_module_but_unfiltered_are_private(preset_api):
    app, client, db_engine, _admin, owner, guest = preset_api
    _as_user(app, owner)
    owner_preset = client.post("/api/v1/presets", json={
        "name": "Owner", "module_type_id": "wait", "settings": {"wait_s": 90},
    }).json()
    _as_user(app, guest)
    guest_preset = client.post("/api/v1/presets", json={
        "name": "Guest", "module_type_id": "wait", "settings": {"wait_s": 30},
    }).json()
    filtered = client.get("/api/v1/presets", params={"module_type_id": "wait"})
    visible = _without_standard_presets(db_engine, filtered.json()["presets"])
    assert {item["id"] for item in visible} == {owner_preset["id"], guest_preset["id"]}
    assert [item["id"] for item in client.get("/api/v1/presets").json()["presets"]] == [guest_preset["id"]]
    assert client.get("/api/v1/presets", params={"module_type_id": "unknown"}).json() == {"presets": []}


def test_preset_updates_create_readable_revisions_and_enforce_ownership(preset_api):
    app, client, _, _admin, owner, guest = preset_api
    _as_user(app, owner)
    created = client.post("/api/v1/presets", json={
        "name": "Revision", "module_type_id": "wait", "settings": {"wait_s": 60},
    }).json()
    updated = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Revision 2", "description": "updated", "settings": {"wait_s": 120}, "locked_keys": [],
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert updated.json()["settings"] == {"wait_s": 120}
    revision = client.get(f"/api/v1/presets/{created['id']}/revisions/1")
    assert revision.status_code == 200, revision.text
    assert revision.json() == {
        "preset_id": created["id"], "revision": 1, "settings": {"wait_s": 60}, "locked_keys": [],
    }

    _as_user(app, guest)
    assert client.get(f"/api/v1/presets/{created['id']}/revisions/1").status_code == 200
    forbidden = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "No", "description": "", "settings": {"wait_s": 20}, "locked_keys": [],
    })
    assert forbidden.status_code == 403
    assert forbidden.json() == {"detail": "Nur Besitzer und Admins dürfen dieses Preset ändern"}

    _as_user(app, owner)
    no_module = client.post("/api/v1/presets", json={"name": "Unshared"}).json()
    _as_user(app, guest)
    assert client.get(f"/api/v1/presets/{no_module['id']}/revisions/1").status_code == 404
    hidden_update = client.put(f"/api/v1/presets/{no_module['id']}", json={
        "name": "Hidden", "description": "", "settings": {}, "locked_keys": [],
    })
    assert hidden_update.status_code == 403
    assert hidden_update.json() == {"detail": "Nur Besitzer und Admins dürfen dieses Preset ändern"}


def test_preset_locked_keys_require_admin_and_admin_can_change_them(preset_api):
    app, client, _, admin, owner, _guest = preset_api
    _as_user(app, owner)
    denied_create = client.post("/api/v1/presets", json={
        "name": "Locked", "module_type_id": "wait", "locked_keys": ["wait_s"],
    })
    assert denied_create.status_code == 403
    assert denied_create.json() == {"detail": "Nur Admins dürfen Einstellungen sperren"}

    created = client.post("/api/v1/presets", json={
        "name": "Unlocked", "module_type_id": "wait", "settings": {"wait_s": 60},
    }).json()
    _as_user(app, admin)
    locked = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Admin lock", "description": "", "settings": {"wait_s": 60}, "locked_keys": ["wait_s", "wait_s"],
    })
    assert locked.status_code == 200, locked.text
    assert locked.json()["locked_keys"] == ["wait_s"]
    _as_user(app, owner)
    unchanged = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Owner overwrite", "description": "", "settings": {"wait_s": 90}, "locked_keys": ["wait_s"],
    })
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["locked_keys"] == ["wait_s"]
    denied_change = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Owner unlock", "description": "", "settings": {"wait_s": 90}, "locked_keys": [],
    })
    assert denied_change.status_code == 403
    assert denied_change.json() == {"detail": "Nur Admins dürfen Einstellungen sperren"}

    _as_user(app, admin)
    admin_update = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Admin unlock", "description": "", "settings": {"wait_s": 90}, "locked_keys": [],
    })
    assert admin_update.status_code == 200, admin_update.text
    assert admin_update.json()["locked_keys"] == []
    assert client.get(f"/api/v1/presets/{created['id']}/revisions/2").json()["locked_keys"] == ["wait_s"]
