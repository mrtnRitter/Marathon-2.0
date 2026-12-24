"""Preset API integration tests backed by local PostgreSQL."""

# IMPORTS
import json

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import event, text

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.codes import create_admin_code
from marathon.server.auth.sessions import AuthUser
from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types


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
    standard = next(item for item in client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"]
                    if item["is_standard"])
    created = client.post("/api/v1/presets", json={
        "name": "  Private  ", "description": "  notes  ", "module_type_id": "wait", "base_preset_id": standard["id"],
    })
    assert created.status_code == 201, created.text
    preset = created.json()
    assert preset["id"].startswith("ps-") and len(preset["id"]) == 15
    int(preset["id"][3:], 16)
    assert preset["name"] == "Private"
    assert preset["description"] == "  notes  "
    assert preset["owner"] == {"id": owner.id, "email": owner.email, "display_name": ""}
    assert preset["updated_at"]
    assert preset["can_edit"] is True
    assert preset["can_share"] is False

    visible = _without_standard_presets(
        db_engine, client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"],
    )
    assert [item["id"] for item in visible] == [preset["id"]]
    assert visible[0]["owner"] == {"id": owner.id, "email": owner.email, "display_name": ""}
    _as_user(app, guest)
    assert preset["id"] not in {item["id"] for item in client.get(
        "/api/v1/presets", params={"module_type_id": "wait"},
    ).json()["presets"]}
    _as_user(app, admin)
    listed = _without_standard_presets(db_engine, client.get("/api/v1/presets").json()["presets"])
    assert len(listed) == 1 and listed[0]["owner"] == visible[0]["owner"]
    assert listed[0]["base_locked_keys"] == []
    assert listed[0]["base_hidden_keys"] == []
    assert "can_reshare" not in listed[0]
    assert listed[0]["can_derive"] is True
    assert listed[0]["share_blocked"] is True
def test_admin_preset_has_no_user_owner(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Admin preset", "module_type_id": "wait"})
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
        response = client.post("/api/v1/presets", json={**payload, "module_type_id": "wait"})
        assert response.status_code == 422
        assert response.json() == {"detail": detail}
    assert not _without_standard_presets(db_engine, client.get("/api/v1/presets").json()["presets"])

    over_both_limits = client.post(
        "/api/v1/presets",
        json={"name": "x" * 101, "description": "x" * 2001, "module_type_id": "wait"},
    )
    assert over_both_limits.status_code == 422
    assert over_both_limits.json() == {"detail": "Name ist zu lang (max. 100 Zeichen)"}

    boundary = client.post(
        "/api/v1/presets",
        json={"name": "x" * 100, "description": "x" * 2000, "module_type_id": "wait"},
    )
    assert boundary.status_code == 201, boundary.text
    assert len(boundary.json()["name"]) == 100
    assert len(boundary.json()["description"]) == 2000
def test_presets_sorted_by_casefolded_name_and_id(preset_api):
    _, client, db_engine, _, _, _ = preset_api
    created = [
        client.post("/api/v1/presets", json={"name": name, "module_type_id": "wait"}).json()
        for name in ("zeta", "Alpha", "beta", "gamma")
    ]
    all_presets = _without_standard_presets(
        db_engine, client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"],
    )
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
    owner_preset = client.post("/api/v1/presets", json={
        "name": "Owner preset", "module_type_id": "wait",
    }).json()
    guest_preset = client.post("/api/v1/presets", json={
        "name": "Guest preset", "module_type_id": "wait",
    }).json()
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE presets SET owner_user_id = CASE id WHEN :owner_preset THEN :owner "
            "WHEN :guest_preset THEN :guest END WHERE id IN (:owner_preset, :guest_preset)"
        ), {"owner_preset": owner_preset["id"], "owner": owner.id,
            "guest_preset": guest_preset["id"], "guest": guest.id})

    _as_user(app, guest)
    visible = _without_standard_presets(
        db_engine, client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"],
    )
    assert [item["id"] for item in visible] == [guest_preset["id"]]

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
    _, client, _, _, _, _ = preset_api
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
    assert preset["hidden_keys"] == []
    assert preset["is_standard"] is False

    without_module = client.post("/api/v1/presets", json={"name": "Legacy preset"})
    assert (without_module.status_code, without_module.json()) == (422, {"detail": "Baustein fehlt"})
def test_preset_saves_empty_required_settings_but_rejects_invalid_values(preset_api):
    _, client, _, _, _, _ = preset_api
    created = None
    for index, empty_value in enumerate((None, "", "   ", [], {})):
        created = client.post("/api/v1/presets", json={
            "name": f"Empty target {index}", "module_type_id": "copy", "settings": {"target": empty_value},
        })
        assert created.status_code == 201, created.text
    assert created is not None
    preset_id = created.json()["id"]

    updated = client.put(f"/api/v1/presets/{preset_id}", json={
        "name": "Empty target", "description": "", "settings": {"target": "   "},
        "locked_keys": [], "hidden_keys": [],
    })
    assert updated.status_code == 200, updated.text

    invalid = client.put(f"/api/v1/presets/{preset_id}", json={
        "name": "Empty target", "description": "", "settings": {"target": "relative/path"},
        "locked_keys": [], "hidden_keys": [],
    })
    assert (invalid.status_code, invalid.json()) == (
        422, {"detail": "Zielordner: Pfad muss absolut sein, z. B. D:\\Ingest oder \\\\server\\freigabe"},
    )


def test_preset_api_validation_contract(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Validation", "module_type_id": "wait"})
    assert created.status_code == 201, created.text
    preset_id = created.json()["id"]
    invalid_creates = [
        ({"name": " "}, "Name fehlt"),
        ({"name": "x" * 101}, "Name ist zu lang (max. 100 Zeichen)"),
        ({"name": "Valid", "description": "x" * 2001}, "Beschreibung ist zu lang (max. 2000 Zeichen)"),
        ({"name": "Unknown module", "module_type_id": "missing"}, "Unbekannter Baustein: missing"),
        ({"name": "No module settings", "settings": {"x": 1}}, "Baustein fehlt"),
        ({"name": "Unknown setting", "module_type_id": "wait", "settings": {"missing": 1}}, "Unbekannte Einstellung: missing"),
        ({"name": "Reserved setting", "module_type_id": "wait", "settings": {"_preset": {}}}, "Unbekannte Einstellung: _preset"),
        ({"name": "Bad wait", "module_type_id": "wait", "settings": {"wait_s": 0}}, "Dauer: Mindestens 1 s"),
        ({"name": "No module locks", "locked_keys": ["x"]}, "Baustein fehlt"),
        ({"name": "Unknown locked setting", "module_type_id": "wait", "locked_keys": ["x"]}, "Unbekannte Einstellung: x"),
    ]
    for payload, detail in invalid_creates:
        response = client.post("/api/v1/presets", json=payload)
        assert response.status_code == 422, response.text
        assert response.json() == {"detail": detail}

    invalid_updates = [
        ("missing", {"name": "Valid", "description": "", "settings": {}, "locked_keys": [], "hidden_keys": []}, 404, "Preset nicht gefunden"),
        (preset_id, {"name": " ", "description": "", "settings": {}, "locked_keys": [], "hidden_keys": []}, 422, "Name fehlt"),
        (preset_id, {"name": "Valid", "description": "x" * 2001, "settings": {}, "locked_keys": [], "hidden_keys": []}, 422, "Beschreibung ist zu lang (max. 2000 Zeichen)"),
        (preset_id, {"name": "Valid", "description": "", "settings": {"wait_s": 0}, "locked_keys": [], "hidden_keys": []}, 422, "Dauer: Mindestens 1 s"),
        (preset_id, {"name": "Valid", "description": "", "settings": {"missing": 1}, "locked_keys": [], "hidden_keys": []}, 422, "Unbekannte Einstellung: missing"),
        (preset_id, {"name": "Valid", "description": "", "settings": {}, "locked_keys": ["missing"], "hidden_keys": []}, 422, "Unbekannte Einstellung: missing"),
        (preset_id, {"name": "Valid", "description": "", "settings": {}, "locked_keys": [], "hidden_keys": [], "module_type_id": "missing"}, 422, "Unbekannter Baustein: missing"),
        (preset_id, {"name": "Valid", "description": "", "settings": {}, "locked_keys": [], "hidden_keys": [], "module_type_id": "transcode"}, 422, "Baustein eines Presets lässt sich nicht ändern"),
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
    owner_preset = client.post("/api/v1/presets", json={
        "name": "Owner", "module_type_id": "wait", "settings": {"wait_s": 90},
    }).json()
    guest_preset = client.post("/api/v1/presets", json={
        "name": "Guest", "module_type_id": "wait", "settings": {"wait_s": 30},
    }).json()
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :owner_id, NULL, 'use'), ('preset', :guest_id, :guest, 'use')"
        ), {"owner_id": owner_preset["id"],
            "guest_id": guest_preset["id"], "guest": guest.id})

    _as_user(app, guest)
    filtered = client.get("/api/v1/presets", params={"module_type_id": "wait"})
    visible = _without_standard_presets(db_engine, filtered.json()["presets"])
    assert {item["id"] for item in visible} == {owner_preset["id"], guest_preset["id"]}
    unfiltered = _without_standard_presets(db_engine, client.get("/api/v1/presets").json()["presets"])
    assert {item["id"] for item in unfiltered} == {owner_preset["id"], guest_preset["id"]}
    assert client.get("/api/v1/presets", params={"module_type_id": "unknown"}).json() == {"presets": []}
def test_preset_updates_create_readable_revisions_and_enforce_ownership(preset_api):
    app, client, db_engine, admin, _owner, guest = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Revision", "module_type_id": "wait", "settings": {"wait_s": 60},
    }).json()
    updated = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Revision 2", "description": "updated", "settings": {"wait_s": 120}, "locked_keys": [], "hidden_keys": [],
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert updated.json()["settings"] == {"wait_s": 120}
    revision = client.get(f"/api/v1/presets/{created['id']}/revisions/1")
    assert revision.status_code == 200, revision.text
    assert revision.json() == {
        "preset_id": created["id"], "revision": 1, "settings": {"wait_s": 60},
        "locked_keys": [], "hidden_keys": [],
    }
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :preset_id, :user_id, 'use')"
        ), {"preset_id": created["id"], "user_id": guest.id})

    _as_user(app, guest)
    assert client.get(f"/api/v1/presets/{created['id']}/revisions/1").status_code == 200
    forbidden = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "No", "description": "", "settings": {"wait_s": 20}, "locked_keys": [], "hidden_keys": [],
    })
    assert (forbidden.status_code, forbidden.json()) == (403, {"detail": "Keine Berechtigung für dieses Preset"})

    _as_user(app, admin)
    unshared = client.post("/api/v1/presets", json={
        "name": "Unshared", "module_type_id": "wait",
    }).json()
    _as_user(app, guest)
    assert client.get(f"/api/v1/presets/{unshared['id']}/revisions/1").status_code == 404
    hidden_update = client.put(f"/api/v1/presets/{unshared['id']}", json={
        "name": "Hidden", "description": "", "settings": {"wait_s": 20}, "locked_keys": [], "hidden_keys": [],
    })
    assert (hidden_update.status_code, hidden_update.json()) == (404, {"detail": "Preset nicht gefunden"})
def test_admin_can_change_preset_locks(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Unlocked", "module_type_id": "wait", "settings": {"wait_s": 60},
    }).json()
    locked = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Admin lock", "description": "", "settings": {"wait_s": 60},
        "locked_keys": ["wait_s", "wait_s"], "hidden_keys": [],
    })
    assert locked.status_code == 200, locked.text
    assert locked.json()["locked_keys"] == ["wait_s"]
    admin_update = client.put(f"/api/v1/presets/{created['id']}", json={
        "name": "Admin unlock", "description": "", "settings": {"wait_s": 90}, "locked_keys": [], "hidden_keys": [],
    })
    assert admin_update.status_code == 200, admin_update.text
    assert admin_update.json()["locked_keys"] == []
    assert client.get(f"/api/v1/presets/{created['id']}/revisions/2").json()["locked_keys"] == ["wait_s"]
# RELEASE B TESTS

def test_preset_management_errors_and_response_fields(preset_api):
    app, client, _, admin, _owner, guest = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Shared", "module_type_id": "wait", "settings": {"wait_s": 30},
    })
    assert created.status_code == 201, created.text
    entry = created.json()
    assert set(entry) == {
        "id", "name", "description", "owner", "updated_at", "module_type_id",
        "module_type_name", "revision", "settings", "locked_keys", "hidden_keys", "is_standard",
        "base_locked_keys", "base_hidden_keys", "share_blocked", "can_edit", "can_derive", "can_share",
    }
    assert entry["owner"] is None
    assert entry["hidden_keys"] == []
    assert entry["is_standard"] is False
    assert entry["can_edit"] is True and entry["can_share"] is True

    _as_user(app, guest)
    put_body = {
        "name": "Changed", "description": "", "settings": {"wait_s": 30},
        "locked_keys": [], "hidden_keys": [],
    }
    responses = [
        client.post("/api/v1/presets", json={"name": "Denied", "module_type_id": "wait"}),
        client.put(f"/api/v1/presets/{entry['id']}", json=put_body),
        client.delete(f"/api/v1/presets/{entry['id']}"),
    ]
    assert [(response.status_code, response.json()) for response in responses] == [
        (422, {"detail": "Basis-Preset fehlt"}),
        (404, {"detail": "Preset nicht gefunden"}),
        (404, {"detail": "Preset nicht gefunden"}),
    ]

    _as_user(app, admin)
    missing_module = client.post("/api/v1/presets", json={"name": "No module"})
    assert (missing_module.status_code, missing_module.json()) == (422, {"detail": "Baustein fehlt"})



def test_invisible_preset_shares_return_not_found(preset_api):
    app, client, _, _, _, guest = preset_api
    preset = client.post("/api/v1/presets", json={"name": "Private shares", "module_type_id": "wait"})
    assert preset.status_code == 201, preset.text
    _as_user(app, guest)
    path = f"/api/v1/access/preset/{preset.json()['id']}/shares"
    for response in (client.get(path), client.put(path, json={"shares": []})):
        assert (response.status_code, response.json()) == (404, {"detail": "Preset nicht gefunden"})


def test_standard_preset_can_be_renamed_and_keeps_module_name_available(preset_api):
    _, client, db_engine, _, _, _ = preset_api
    standard = next(
        item for item in client.get("/api/v1/presets", params={"module_type_id": "copy"}).json()["presets"]
        if item["is_standard"]
    )
    assert standard["name"] == "Kopieren"
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO workflows (id, name, owner_user_id, current_version) "
            "VALUES ('standard-rename-flow', 'Standard rename', NULL, 1)"
        ))
        connection.execute(text(
            "INSERT INTO workflow_versions (workflow_id, version) VALUES ('standard-rename-flow', 1)"
        ))
        connection.execute(text(
            "INSERT INTO workflow_modules "
            "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
            "VALUES ('standard-rename-flow', 1, 'copy-module', 'copy', 'Kopieren', 0, 0, CAST(:settings AS jsonb))"
        ), {"settings": json.dumps({"_preset": {"id": standard["id"], "revision": standard["revision"]}})})

    body = {
        "name": "Schneewittchen", "description": standard["description"], "settings": {**standard["settings"], "target": r"\\server\share"},
        "locked_keys": standard["locked_keys"], "hidden_keys": standard["hidden_keys"],
    }
    renamed = client.put(f"/api/v1/presets/{standard['id']}", json=body)
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Schneewittchen"
    assert renamed.json()["revision"] == standard["revision"] + 1
    with db_engine.connect() as connection:
        module_name = connection.execute(text(
            "SELECT name FROM workflow_modules WHERE workflow_id = 'standard-rename-flow' AND version = 1"
        )).scalar_one()
    assert module_name == "Schneewittchen"

    base_name = standard["module_type_name"]
    returned = client.put(f"/api/v1/presets/{standard['id']}", json={**body, "name": base_name})
    assert returned.status_code == 200, returned.text
    renamed_again = client.put(f"/api/v1/presets/{standard['id']}", json=body)
    assert renamed_again.status_code == 200, renamed_again.text
    other = client.post("/api/v1/presets", json={
        "name": "Other copy", "module_type_id": "copy", "settings": body["settings"],
    })
    assert other.status_code == 201, other.text
    module_name = client.put(f"/api/v1/presets/{other.json()['id']}", json={
        "name": base_name, "description": "", "settings": body["settings"], "locked_keys": [], "hidden_keys": [],
    })
    assert module_name.status_code == 200, module_name.text
    conflict = client.put(f"/api/v1/presets/{other.json()['id']}", json={
        "name": "Schneewittchen", "description": "", "settings": body["settings"], "locked_keys": [], "hidden_keys": [],
    })
    assert (conflict.status_code, conflict.json()) == (
        422, {"detail": "Name bereits vergeben: Schneewittchen"},
    )
    deleted = client.delete(f"/api/v1/presets/{standard['id']}")
    assert (deleted.status_code, deleted.json()) == (
        409, {"detail": "Standard-Presets lassen sich nicht löschen"},
    )


def test_hidden_keys_standard_rules_and_revision_history(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Hidden", "module_type_id": "wait", "settings": {"wait_s": 60},
        "hidden_keys": ["wait_s", "wait_s"],
    })
    assert created.status_code == 201, created.text
    preset = created.json()
    assert preset["hidden_keys"] == ["wait_s"]
    revision = client.get(f"/api/v1/presets/{preset['id']}/revisions/1")
    assert revision.status_code == 200, revision.text
    assert revision.json() == {
        "preset_id": preset["id"], "revision": 1, "settings": {"wait_s": 60},
        "locked_keys": [], "hidden_keys": ["wait_s"],
    }

    invalid = client.post("/api/v1/presets", json={
        "name": "Unknown hidden", "module_type_id": "wait", "hidden_keys": ["_layout"],
    })
    assert (invalid.status_code, invalid.json()) == (422, {"detail": "Unbekannte Einstellung: _layout"})
    invalid_setting = client.post("/api/v1/presets", json={
        "name": "Reserved", "module_type_id": "wait", "settings": {"_preset": {}},
    })
    assert (invalid_setting.status_code, invalid_setting.json()) == (422, {"detail": "Unbekannte Einstellung: _preset"})
    layout_setting = client.post("/api/v1/presets", json={
        "name": "Reserved layout", "module_type_id": "wait", "settings": {"_layout": {}},
    })
    assert (layout_setting.status_code, layout_setting.json()) == (422, {"detail": "Unbekannte Einstellung: _layout"})

    standards = client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"]
    standard = next(item for item in standards if item["is_standard"])
    assert standard["name"] == "Warten"
    assert standards[0]["id"] == standard["id"]
    standard_body = {
        "name": "Warten", "description": "", "settings": {"wait_s": 45},
        "locked_keys": [], "hidden_keys": [],
    }
    changed = client.put(f"/api/v1/presets/{standard['id']}", json=standard_body)
    assert changed.status_code == 200, changed.text
    assert changed.json()["settings"] == {"wait_s": 45}

    locked = client.put(f"/api/v1/presets/{standard['id']}", json={
        **standard_body, "locked_keys": ["_preset", "wait_s"],
    })
    assert locked.status_code == 200, locked.text
    assert locked.json()["locked_keys"] == ["_preset", "wait_s"]
    hidden = client.put(f"/api/v1/presets/{standard['id']}", json={**standard_body, "hidden_keys": ["wait_s"]})
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["hidden_keys"] == ["wait_s"]
    deleted = client.delete(f"/api/v1/presets/{standard['id']}")
    assert (deleted.status_code, deleted.json()) == (
        409, {"detail": "Standard-Presets lassen sich nicht löschen"},
    )
    duplicate = client.post("/api/v1/presets", json={
        "name": "Warten", "module_type_id": "wait", "settings": {"wait_s": 30},
    })
    assert (duplicate.status_code, duplicate.json()) == (
        422, {"detail": "Name bereits vergeben: Warten"},
    )


def test_preset_visibility_uses_owner_and_shares(preset_api):
    app, client, db_engine, admin, owner, guest = preset_api
    owner_legacy = client.post("/api/v1/presets", json={
        "name": "Legacy owner", "module_type_id": "wait",
    }).json()
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE presets SET owner_user_id = :owner WHERE id = :id"), {
            "owner": owner.id, "id": owner_legacy["id"],
        })

    direct = client.post("/api/v1/presets", json={
        "name": "Direct", "module_type_id": "wait",
    }).json()
    all_users = client.post("/api/v1/presets", json={
        "name": "All users", "module_type_id": "wait",
    }).json()
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :id, :user_id, 'use'), ('preset', :all_id, NULL, 'use')"
        ), {"id": direct["id"], "user_id": guest.id, "all_id": all_users["id"]})

    without_module_id = "ps-legacy-no-module"
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO presets (id, name, owner_user_id, settings, locked_keys) "
            "VALUES (:id, 'Legacy without module', :owner, '{}'::jsonb, '[]'::jsonb)"
        ), {"id": without_module_id, "owner": owner.id})
        connection.execute(text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys, hidden_keys) "
            "VALUES (:id, 1, '{}'::jsonb, '[]'::jsonb, '[]'::jsonb)"
        ), {"id": without_module_id})

    _as_user(app, guest)
    guest_ids = {item["id"] for item in client.get("/api/v1/presets", params={"module_type_id": "wait"})
                 .json()["presets"]}
    assert direct["id"] in guest_ids and all_users["id"] in guest_ids
    assert owner_legacy["id"] not in guest_ids and without_module_id not in guest_ids

    _as_user(app, owner)
    owner_ids = {item["id"] for item in client.get("/api/v1/presets", params={"module_type_id": "wait"})
                  .json()["presets"]}
    assert owner_legacy["id"] in owner_ids
    assert direct["id"] not in owner_ids
    assert without_module_id not in {item["id"] for item in client.get("/api/v1/presets").json()["presets"]}

    _as_user(app, admin)
    admin_ids = {item["id"] for item in client.get("/api/v1/presets").json()["presets"]}
    assert {owner_legacy["id"], direct["id"], all_users["id"], without_module_id} <= admin_ids


def test_preset_soft_delete_hides_and_rejects_future_management(preset_api):
    app, client, db_engine, admin, _owner, guest = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Trash", "module_type_id": "wait",
    }).json()
    deleted = client.delete(f"/api/v1/presets/{created['id']}")
    assert deleted.status_code == 204 and deleted.content == b""
    with db_engine.connect() as connection:
        deleted_at = connection.execute(text(
            "SELECT deleted_at FROM presets WHERE id = :id"
        ), {"id": created["id"]}).scalar_one()
    assert deleted_at is not None

    update_body = {
        "name": "Trash", "description": "", "settings": {"wait_s": 30},
        "locked_keys": [], "hidden_keys": [],
    }
    for response in (
        client.put(f"/api/v1/presets/{created['id']}", json=update_body),
        client.delete(f"/api/v1/presets/{created['id']}"),
        client.get(f"/api/v1/presets/{created['id']}/revisions/1"),
    ):
        assert (response.status_code, response.json()) == (404, {"detail": "Preset nicht gefunden"})
    assert created["id"] not in {item["id"] for item in client.get("/api/v1/presets").json()["presets"]}
    _as_user(app, guest)
    assert created["id"] not in {item["id"] for item in client.get("/api/v1/presets").json()["presets"]}
    _as_user(app, admin)


def test_revision_is_readable_through_shared_workflow_module(preset_api):
    app, client, db_engine, _admin, _owner, guest = preset_api
    preset = client.post("/api/v1/presets", json={
        "name": "Workflow reference", "module_type_id": "wait", "settings": {"wait_s": 60}, "hidden_keys": ["wait_s"],
    }).json()
    workflow_response = client.post("/api/v1/workflows", json={"name": "Readable workflow"})
    assert workflow_response.status_code == 201, workflow_response.text
    workflow_id = workflow_response.json()["id"]
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO workflow_modules "
            "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
            "VALUES (:workflow_id, 1, 'module-1', 'wait', 'Wait', 0, 0, CAST(:settings AS jsonb))"
        ), {"workflow_id": workflow_id, "settings": json.dumps({
            "_preset": {"id": preset["id"], "revision": 1}, "wait_s": 60,
        })})
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', :workflow_id, :user_id, 'view')"
        ), {"workflow_id": workflow_id, "user_id": guest.id})

    _as_user(app, guest)
    assert client.get(f"/api/v1/presets/{preset['id']}").status_code == 404
    revision = client.get(f"/api/v1/presets/{preset['id']}/revisions/1")
    assert revision.status_code == 200, revision.text
    assert revision.json()["preset_id"] == preset["id"]
    assert revision.json()["hidden_keys"] == ["wait_s"]
    assert revision.json()["settings"] == {}



def test_preset_shares_are_limited_to_use(preset_api):
    _, client, _, _, owner, _guest = preset_api
    preset = client.post("/api/v1/presets", json={
        "name": "Share levels", "module_type_id": "wait",
    }).json()
    response = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
        "shares": [{"user_id": owner.id, "access": "use"}, {"user_id": None, "access": "use"}],
    })
    assert response.status_code == 200, response.text
    assert [share["access"] for share in response.json()["shares"]] == ["use", "use"]
    for invalid_access in ("view", "edit", "owner", "invalid"):
        invalid = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
            "shares": [{"user_id": owner.id, "access": invalid_access}],
        })
        assert (invalid.status_code, invalid.json()) == (
            422, {"detail": f"Ungültige Freigabestufe: {invalid_access}"},
        )



def test_put_requires_hidden_keys_without_changing_saved_keys(preset_api):
    _, client, db_engine, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Required hidden keys", "module_type_id": "wait", "hidden_keys": ["wait_s"],
    })
    assert created.status_code == 201, created.text
    preset_id = created.json()["id"]

    response = client.put(f"/api/v1/presets/{preset_id}", json={
        "name": "Changed", "description": "", "settings": {"wait_s": 30}, "locked_keys": [],
    })
    assert response.status_code == 422
    with db_engine.connect() as connection:
        saved = connection.execute(text(
            "SELECT hidden_keys, revision FROM presets WHERE id = :id"
        ), {"id": preset_id}).mappings().one()
    assert saved["hidden_keys"] == ["wait_s"]
    assert saved["revision"] == 1


def test_preset_descriptions_preserve_whitespace_and_count_raw_length(preset_api):
    _, client, _, _, _, _ = preset_api
    too_long = client.post("/api/v1/presets", json={
        "name": "Whitespace limit", "description": " " * 2001, "module_type_id": "wait",
    })
    assert (too_long.status_code, too_long.json()) == (
        422, {"detail": "Beschreibung ist zu lang (max. 2000 Zeichen)"},
    )

    created = client.post("/api/v1/presets", json={
        "name": "Whitespace description", "description": "  keep me  ", "module_type_id": "wait",
    })
    assert created.status_code == 201, created.text
    assert created.json()["description"] == "  keep me  "
    updated = client.put(f"/api/v1/presets/{created.json()['id']}", json={
        "name": "Whitespace description", "description": "  keep updated  ",
        "settings": {"wait_s": 30}, "locked_keys": [], "hidden_keys": [],
    })
    assert updated.status_code == 200, updated.text
    assert updated.json()["description"] == "  keep updated  "



def test_preset_display_names_are_unique_across_modules_and_module_names(preset_api):
    _, client, _, _, _, _ = preset_api
    watch_settings = {
        "path": r"\\server\share", "include": ".mov", "exclude": ".tmp",
        "wait_s": 30, "recursive": False,
    }
    first = client.post("/api/v1/presets", json={
        "name": "Casefold name", "module_type_id": "wait",
    })
    assert first.status_code == 201, first.text

    duplicate = client.post("/api/v1/presets", json={
        "name": "  CASEFOLD NAME  ", "module_type_id": "watchfolder", "settings": watch_settings,
    })
    assert (duplicate.status_code, duplicate.json()) == (
        422, {"detail": "Name bereits vergeben: CASEFOLD NAME"},
    )

    module_name = client.post("/api/v1/presets", json={
        "name": "Warten", "module_type_id": "watchfolder", "settings": watch_settings,
    })
    assert (module_name.status_code, module_name.json()) == (
        422, {"detail": "Name bereits vergeben: Warten"},
    )

    second = client.post("/api/v1/presets", json={
        "name": "Another preset", "module_type_id": "watchfolder", "settings": watch_settings,
    })
    assert second.status_code == 201, second.text
    updated = client.put(f"/api/v1/presets/{second.json()['id']}", json={
        "name": " casefold NAME ", "description": "", "settings": second.json()["settings"],
        "locked_keys": [], "hidden_keys": [],
    })
    assert (updated.status_code, updated.json()) == (
        422, {"detail": "Name bereits vergeben: casefold NAME"},
    )


def test_put_can_hide_preset_selection(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Hidden selector", "module_type_id": "wait",
    })
    assert created.status_code == 201, created.text
    response = client.put(f"/api/v1/presets/{created.json()['id']}", json={
        "name": "Hidden selector", "settings": {}, "locked_keys": [], "hidden_keys": ["_preset"],
    })
    assert response.status_code == 200, response.text
    assert response.json()["hidden_keys"] == ["_preset"]
    assert "_preset" not in response.json()["settings"]




def test_sync_renames_standard_presets_and_updates_current_modules(preset_api):
    _, client, db_engine, _, _, _ = preset_api
    specs = load_catalog()
    wait_standard = next(item for item in client.get(
        "/api/v1/presets", params={"module_type_id": "wait"},
    ).json()["presets"] if item["is_standard"])
    workflow_response = client.post("/api/v1/workflows", json={"name": "Sync standard preset"})
    assert workflow_response.status_code == 201, workflow_response.text
    workflow = workflow_response.json()
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    saved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json={
        "base_version": workflow["version"],
        "modules": [{
            "id": "wait-module", "type_id": "wait", "name": "Ignored name",
            "description": "Ignored description", "position": {"x": 1, "y": 2},
            "settings": {"_preset": {"id": wait_standard["id"], "revision": wait_standard["revision"]},
                         **wait_standard["settings"]},
        }],
        "connections": [],
    }, headers=headers)
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]

    with db_engine.begin() as connection:
        revision = connection.execute(
            text("SELECT revision FROM presets WHERE id = :id"), {"id": wait_standard["id"]},
        ).scalar_one()
        connection.execute(
            text("UPDATE presets SET name = 'Standard', description = '' WHERE id = :id"),
            {"id": wait_standard["id"]},
        )
        connection.execute(
            text("UPDATE workflow_modules SET name = 'Standard' WHERE workflow_id = :workflow_id "
                 "AND version = :version AND id = 'wait-module'"),
            {"workflow_id": workflow["id"], "version": version},
        )
        sync_module_types(connection, specs)
        standard = connection.execute(
            text("SELECT name, description, revision FROM presets WHERE id = :id"),
            {"id": wait_standard["id"]},
        ).mappings().one()
        sync_module_types(connection, specs)
        standard_after_resync = connection.execute(
            text("SELECT name, description, revision FROM presets WHERE id = :id"),
            {"id": wait_standard["id"]},
        ).mappings().one()
        copy_standard = connection.execute(
            text("SELECT preset.name FROM presets AS preset JOIN module_types AS module "
                 "ON module.id = preset.module_type_id WHERE module.name = 'Kopieren' AND preset.is_standard"),
        ).scalar_one()
        assert standard_after_resync == standard
        assert standard["name"] == "Warten"
        assert standard["revision"] == revision
        assert standard["description"] == connection.execute(
            text("SELECT description FROM module_types WHERE id = 'wait'")
        ).scalar_one()
        assert copy_standard == "Kopieren"

    graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert graph.status_code == 200, graph.text
    assert graph.json()["version"] == version
    assert graph.json()["modules"][0]["name"] == "Warten"
    assert graph.json()["modules"][0]["description"] == standard["description"]


def test_restoring_preset_with_taken_display_name_returns_conflict(preset_api):
    _, client, _, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Reused preset name", "module_type_id": "wait",
    })
    assert created.status_code == 201, created.text
    preset = created.json()
    deleted = client.delete(f"/api/v1/presets/{preset['id']}")
    assert deleted.status_code == 204, deleted.text
    replacement = client.post("/api/v1/presets", json={
        "name": "Reused preset name", "module_type_id": "watchfolder",
        "settings": {
            "path": r"\\server\share", "include": ".mov", "exclude": ".tmp",
            "wait_s": 30, "recursive": False,
        },
    })
    assert replacement.status_code == 201, replacement.text
    restored = client.post(f"/api/v1/trash/preset/{preset['id']}/restore")
    assert (restored.status_code, restored.json()) == (
        409, {"detail": "Name bereits vergeben: Reused preset name"},
    )


def test_update_preset_returns_existing_inherited_and_sharing_fields(preset_api):
    """The update response preserves stored metadata rather than replacing it with defaults."""
    _, client, db_engine, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={
        "name": "Stored fields", "module_type_id": "watchfolder",
        "locked_keys": ["wait_s"], "hidden_keys": ["recursive"],
    })
    assert created.status_code == 201, created.text
    preset_id = created.json()["id"]
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE presets SET base_locked_keys = '[\"wait_s\"]', base_hidden_keys = '[\"recursive\"]', "
            "share_blocked = true WHERE id = :id"
        ), {"id": preset_id})

    updated = client.put(f"/api/v1/presets/{preset_id}", json={
        "name": "Updated fields", "description": "", "settings": {}, "locked_keys": ["wait_s"], "hidden_keys": ["recursive"],
    })
    assert updated.status_code == 200, updated.text
    assert {key: updated.json()[key] for key in (
        "base_locked_keys", "base_hidden_keys", "share_blocked",
    )} == {
        "base_locked_keys": ["wait_s"], "base_hidden_keys": ["recursive"],
        "share_blocked": True,
    }
    assert "can_reshare" not in updated.json()


def _share_preset_for_test(db_engine, preset_id: str, user_id: str | None, access: str = "use") -> None:
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :id, :user_id, :access)"
        ), {"id": preset_id, "user_id": user_id, "access": access})


@pytest.mark.parametrize("case", ["missing", "unknown", "deleted", "private", "wrong_module"])
def test_preset_base_validation_precedes_metadata(preset_api, case):
    app, client, db_engine, _, owner, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Base check", "module_type_id": "wait"})
    assert created.status_code == 201, created.text
    preset_id = created.json()["id"]
    if case == "deleted":
        _share_preset_for_test(db_engine, preset_id, owner.id)
        assert client.delete(f"/api/v1/presets/{preset_id}").status_code == 204
    if case == "wrong_module":
        _share_preset_for_test(db_engine, preset_id, owner.id)
    _as_user(app, owner)
    module_type_id = "watchfolder" if case == "wrong_module" else "wait"
    base_id = {"missing": None, "unknown": "unknown-preset"}.get(case, preset_id)
    response = client.post("/api/v1/presets", json={
        "name": "", "module_type_id": module_type_id, "base_preset_id": base_id,
    })
    detail = "Basis-Preset fehlt" if case == "missing" else "Basis-Preset nicht verfügbar"
    assert (response.status_code, response.json()) == (422, {"detail": detail})


@pytest.fixture
def locked_preset_base(preset_api):
    app, client, db_engine, _, owner, _ = preset_api
    response = client.post("/api/v1/presets", json={
        "name": "Locked base", "module_type_id": "watchfolder",
        "settings": {"path": r"\\server\share", "exclude": ".tmp", "wait_s": 30, "recursive": True},
        "locked_keys": ["wait_s"], "hidden_keys": ["recursive"],
    })
    assert response.status_code == 201, response.text
    base = response.json()
    _share_preset_for_test(db_engine, base["id"], owner.id, access="reshare")
    return base


def test_preset_derivation_merges_values_and_normalizes_key_lists(preset_api, locked_preset_base):
    app, client, _, admin, owner, _ = preset_api
    _as_user(app, owner)
    response = client.post("/api/v1/presets", json={
        "name": "Derived values", "module_type_id": "watchfolder", "base_preset_id": locked_preset_base["id"],
        "settings": {"exclude": ".avi", "wait_s": "invalid", "recursive": False},
        "locked_keys": ["wait_s", "path", "path", "_preset"], "hidden_keys": ["exclude", "exclude"],
    })
    assert response.status_code == 201, response.text
    child = response.json()
    assert child["base_locked_keys"] == ["wait_s"]
    assert child["base_hidden_keys"] == ["recursive"]
    assert child["locked_keys"] == ["_preset", "path", "wait_s"]
    assert child["hidden_keys"] == ["exclude", "recursive"]
    expected = {**locked_preset_base["settings"], "exclude": ".avi"}
    assert child["settings"] == {key: value for key, value in expected.items() if key != "recursive"}
    _as_user(app, admin)
    assert client.get(f"/api/v1/presets/{child['id']}/revisions/1").json()["settings"] == expected


def test_preset_derivation_from_own_base_keeps_only_original_inherited_keys(preset_api, locked_preset_base):
    app, client, _, _, owner, _ = preset_api
    _as_user(app, owner)
    body = {"module_type_id": "watchfolder", "hidden_keys": ["exclude"], "locked_keys": ["path"]}
    first = client.post("/api/v1/presets", json={**body, "name": "First child", "base_preset_id": locked_preset_base["id"]})
    assert first.status_code == 201, first.text
    second = client.post("/api/v1/presets", json={
        "name": "Second child", "module_type_id": "watchfolder", "base_preset_id": first.json()["id"],
        "settings": {"exclude": ".ignored"},
    })
    assert second.status_code == 201, second.text
    child = second.json()
    assert child["base_locked_keys"] == ["wait_s"] and child["base_hidden_keys"] == ["recursive"]
    assert child["locked_keys"] == ["path", "wait_s"] and child["hidden_keys"] == ["exclude", "recursive"]
    assert child["settings"]["exclude"] == ".tmp"
    assert child["share_blocked"] is False and child["can_derive"] is True
    assert "can_reshare" not in child


def test_admin_preset_with_base_stays_ownerless_and_has_no_inherited_restrictions(preset_api, locked_preset_base):
    _, client, db_engine, _, _, _ = preset_api
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE presets SET share_blocked = true WHERE id = :id"), {"id": locked_preset_base["id"]})
    response = client.post("/api/v1/presets", json={
        "name": "Admin child", "module_type_id": "watchfolder", "base_preset_id": locked_preset_base["id"],
        "settings": {"wait_s": "invalid", "recursive": False},
    })
    assert response.status_code == 201, response.text
    child = response.json()
    assert child["owner"] is None
    assert child["base_locked_keys"] == child["base_hidden_keys"] == []
    assert child["share_blocked"] is True and child["can_derive"] is True
    assert "can_reshare" not in child
    for field in ("settings", "locked_keys", "hidden_keys"):
        assert child[field] == locked_preset_base[field]


@pytest.mark.parametrize("audience", ["direct", "all"])
def test_preset_can_share_and_can_edit_follow_ownership_and_forwarding(preset_api, locked_preset_base, audience):
    app, client, db_engine, admin, owner, guest = preset_api
    preset_id = locked_preset_base["id"]
    if audience == "all":
        _share_preset_for_test(db_engine, preset_id, None)
    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE object_shares SET access = 'reshare' "
            "WHERE object_type = 'preset' AND object_id = :id "
            "AND user_id IS NOT DISTINCT FROM :user_id"
        ), {"id": preset_id, "user_id": None if audience == "all" else owner.id})
    _as_user(app, owner if audience == "direct" else guest)
    visible = next(item for item in client.get("/api/v1/presets").json()["presets"] if item["id"] == preset_id)
    assert visible["can_edit"] is False and visible["can_share"] is True
    child = client.post("/api/v1/presets", json={
        "name": "Shareable child", "module_type_id": "watchfolder", "base_preset_id": preset_id,
    })
    assert child.status_code == 201, child.text
    entry = child.json()
    assert entry["can_edit"] is True and entry["can_share"] is True
    assert entry["share_blocked"] is False and entry["can_derive"] is True
    assert "can_reshare" not in entry
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE presets SET share_blocked = true WHERE id = :id"), {"id": preset_id})
    blocked = client.post("/api/v1/presets", json={
        "name": "Blocked child", "module_type_id": "watchfolder", "base_preset_id": preset_id,
    })
    assert blocked.status_code == 201, blocked.text
    assert blocked.json()["share_blocked"] is True and blocked.json()["can_share"] is False
    _as_user(app, admin)
    entries = {item["id"]: item for item in client.get("/api/v1/presets").json()["presets"]}
    assert entries[blocked.json()["id"]]["can_share"] is True


@pytest.fixture
def derived_preset(preset_api, locked_preset_base):
    app, client, _, _, owner, _ = preset_api
    _as_user(app, owner)
    response = client.post("/api/v1/presets", json={
        "name": "Derived preset", "module_type_id": "watchfolder", "base_preset_id": locked_preset_base["id"],
        "hidden_keys": ["exclude"],
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_preset_write_rights_distinguish_owner_shared_hidden_and_standard(preset_api, derived_preset):
    app, client, db_engine, admin, owner, guest = preset_api
    preset_id = derived_preset["id"]
    path = f"/api/v1/presets/{preset_id}"
    body = {"name": "", "settings": {}, "locked_keys": [], "hidden_keys": []}
    _as_user(app, guest)
    assert client.delete(path).json() == {"detail": "Preset nicht gefunden"}
    _share_preset_for_test(db_engine, preset_id, guest.id)
    for response in (client.put(path, json=body), client.delete(path)):
        assert (response.status_code, response.json()) == (403, {"detail": "Keine Berechtigung für dieses Preset"})
    standard = next(item for item in client.get("/api/v1/presets", params={"module_type_id": "wait"}).json()["presets"]
                    if item["is_standard"])
    standard_path = f"/api/v1/presets/{standard['id']}"
    assert standard["can_edit"] is False and standard["can_share"] is False
    for response in (client.put(standard_path, json=body), client.delete(standard_path)):
        assert (response.status_code, response.json()) == (403, {"detail": "Nur für Admins"})
    _as_user(app, admin)
    assert client.delete(standard_path).status_code == 409
    _as_user(app, owner)
    assert client.delete(path).status_code == 204
    missing = client.put(path, json={**body, "name": "Deleted preset"})
    assert (missing.status_code, missing.json()) == (404, {"detail": "Preset nicht gefunden"})


@pytest.mark.parametrize(("list_name", "label"), [("locked_keys", "Wartezeit"), ("hidden_keys", "Unterordner einbeziehen")])
def test_owner_cannot_remove_inherited_preset_keys(preset_api, derived_preset, list_name, label):
    _, client, _, _, _, _ = preset_api
    body = {"name": "", "settings": {}, "locked_keys": ["wait_s"], "hidden_keys": ["recursive"]}
    body[list_name] = []
    response = client.put(f"/api/v1/presets/{derived_preset['id']}", json=body)
    assert (response.status_code, response.json()) == (422, {"detail": f"{label}: geerbte Sperre lässt sich nicht lösen"})


def test_owner_cannot_remove_inherited_hidden_preset_selection(preset_api):
    app, client, db_engine, _, owner, _ = preset_api
    base = client.post("/api/v1/presets", json={
        "name": "Hidden selector base", "module_type_id": "wait", "hidden_keys": ["_preset"],
    })
    assert base.status_code == 201, base.text
    base_id = base.json()["id"]
    _share_preset_for_test(db_engine, base_id, owner.id, access="reshare")
    _as_user(app, owner)
    derived = client.post("/api/v1/presets", json={
        "name": "Hidden selector derived", "module_type_id": "wait", "base_preset_id": base_id,
    })
    assert derived.status_code == 201, derived.text
    assert derived.json()["base_hidden_keys"] == ["_preset"]
    response = client.put(f"/api/v1/presets/{derived.json()['id']}", json={
        "name": "Hidden selector derived", "settings": {}, "locked_keys": [], "hidden_keys": [],
    })
    assert (response.status_code, response.json()) == (
        422, {"detail": "Preset: geerbte Sperre lässt sich nicht lösen"},
    )


def test_owner_updates_only_non_inherited_values_and_admin_can_override(preset_api, derived_preset):
    app, client, _, admin, _, _ = preset_api
    path = f"/api/v1/presets/{derived_preset['id']}"
    body = {"name": "Updated child", "settings": {**derived_preset["settings"], "wait_s": "invalid", "exclude": ".avi"},
            "locked_keys": ["wait_s", "exclude"], "hidden_keys": ["recursive"]}
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["revision"] == 2
    assert response.json()["locked_keys"] == ["exclude", "wait_s"]
    assert response.json()["settings"]["wait_s"] == 30
    assert response.json()["settings"]["exclude"] == ".avi"
    assert "recursive" not in response.json()["settings"]
    _as_user(app, admin)
    assert client.get(f"{path}/revisions/2").json()["settings"]["recursive"] is True
    response = client.put(path, json={**body, "settings": {**body["settings"], "wait_s": 90, "recursive": False},
                                      "locked_keys": [], "hidden_keys": []})
    assert response.status_code == 200, response.text
    assert response.json()["settings"]["wait_s"] == 90 and response.json()["settings"]["recursive"] is False
    assert response.json()["locked_keys"] == response.json()["hidden_keys"] == []


def test_preset_settings_redaction_uses_viewer_and_historical_hidden_keys(preset_api, derived_preset):
    app, client, db_engine, admin, owner, guest = preset_api
    preset_id = derived_preset["id"]
    path = f"/api/v1/presets/{preset_id}"
    _share_preset_for_test(db_engine, preset_id, guest.id)
    edited = client.put(path, json={
        "name": "With different hidden keys", "settings": derived_preset["settings"],
        "locked_keys": ["wait_s"], "hidden_keys": ["recursive", "path"],
    })
    assert edited.status_code == 200, edited.text
    for actor, hidden_current, hidden_history in (
        (guest, {"recursive", "path"}, {"recursive", "exclude"}),
        (owner, {"recursive"}, {"recursive"}),
        (admin, set(), set()),
    ):
        _as_user(app, actor)
        entry = next(item for item in client.get("/api/v1/presets").json()["presets"] if item["id"] == preset_id)
        revision = client.get(f"{path}/revisions/1").json()
        keys = {"recursive", "path", "exclude", "include", "wait_s"}
        assert set(entry["settings"]) == keys - hidden_current
        assert set(revision["settings"]) == keys - hidden_history
        assert revision["hidden_keys"] == ["exclude", "recursive"]


@pytest.mark.parametrize("removed", ["locked_keys", "hidden_keys"])
def test_owner_can_update_after_admin_removes_inherited_key(preset_api, derived_preset, removed):
    app, client, _, admin, owner, _ = preset_api
    path = f"/api/v1/presets/{derived_preset['id']}"
    body = {
        "name": "Released restriction",
        "settings": {**derived_preset["settings"], "recursive": True},
        "locked_keys": [] if removed == "locked_keys" else ["wait_s"],
        "hidden_keys": ["exclude"] if removed == "hidden_keys" else ["exclude", "recursive"],
    }
    _as_user(app, admin)
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text

    _as_user(app, owner)
    released_key, value = ("wait_s", 90) if removed == "locked_keys" else ("recursive", False)
    body["settings"][released_key] = value
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["settings"][released_key] == value
    assert response.json()["base_locked_keys"] == body["locked_keys"]
    assert response.json()["base_hidden_keys"] == [key for key in body["hidden_keys"] if key != "exclude"]


@pytest.mark.parametrize(("method", "lock"), [("POST", "name"), ("PUT", "name"), ("PUT", "row"), ("DELETE", "row")])
def test_preset_lock_timeout_returns_conflict_without_changes(preset_api, method, lock):
    _, client, db_engine, _, _, _ = preset_api
    collection = "/api/v1/presets"
    body = {"name": "Locked preset", "module_type_id": "wait", "settings": {"wait_s": 30},
            "locked_keys": [], "hidden_keys": []}
    created = client.post(collection, json=body)
    assert created.status_code == 201, created.text
    path = f"{collection}/{created.json()['id']}"
    before = client.get(collection).json()
    revision = client.get(f"{path}/revisions/1").json()

    def shorten_test_timeout(connection, cursor, statement, parameters, context, executemany):
        if statement == "SET LOCAL lock_timeout = '10s'":
            statement = "SET LOCAL lock_timeout = '100ms'"
        return statement, parameters

    def bound_test_query(connection):
        connection.exec_driver_sql("SET LOCAL statement_timeout = '3s'")

    with db_engine.begin() as blocker:
        if lock == "name":
            blocker.execute(text("SELECT pg_advisory_xact_lock(842672415)"))
        else:
            blocker.execute(text("SELECT id FROM presets WHERE id = :id FOR UPDATE"), {"id": created.json()["id"]})
        event.listen(db_engine, "before_cursor_execute", shorten_test_timeout, retval=True)
        event.listen(db_engine, "begin", bound_test_query)
        try:
            if method == "DELETE":
                response = client.delete(path)
            else:
                response = client.request(method, collection if method == "POST" else path,
                                          json={**body, "name": "Concurrent change", "settings": {"wait_s": 90}})
        finally:
            event.remove(db_engine, "begin", bound_test_query)
            event.remove(db_engine, "before_cursor_execute", shorten_test_timeout)

    assert (response.status_code, response.json()) == (
        409, {"detail": "Das Preset wird gerade geändert. Versuche es erneut."},
    )
    assert client.get(collection).json() == before
    assert client.get(f"{path}/revisions/1").json() == revision
    assert client.get(f"{path}/revisions/2").status_code == 404


def test_preset_deadlock_rolls_back(preset_api, monkeypatch):
    from psycopg.errors import DeadlockDetected
    from sqlalchemy.exc import OperationalError
    from marathon.server.api import presets
    _, client, engine, _, _, _ = preset_api
    created = client.post("/api/v1/presets", json={"name": "Deadlock preset", "module_type_id": "wait"})
    assert created.status_code == 201, created.text
    preset = created.json()
    original = presets.update_preset

    def deadlocked(*args, **kwargs):
        original(*args, **kwargs)
        raise OperationalError(None, None, DeadlockDetected())

    monkeypatch.setattr(presets, "update_preset", deadlocked)
    response = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": "Changed", "module_type_id": "wait", "settings": preset["settings"],
        "locked_keys": preset["locked_keys"], "hidden_keys": preset["hidden_keys"],
    })
    assert (response.status_code, response.json()) == (409, {"detail": "Das Preset wird gerade geändert. Versuche es erneut."})
    with engine.connect() as connection:
        assert connection.execute(text("SELECT name FROM presets WHERE id = :id"), {"id": preset["id"]}).scalar_one() == "Deadlock preset"
