"""Tests for stale preset and profile notices on workflows."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def notices_api(db_engine):
    """Provide admin and guest sessions with a synchronized module catalog."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "guest", email_domain="workflow-notices.local")
    app = create_app(engine=db_engine, sync_catalog=True)
    sign_in(app, users["admin"])
    with TestClient(app) as client:
        yield app, client, db_engine, users


# FUNC
def _create_workflow(client, name: str) -> tuple[dict, dict[str, str]]:
    response = client.post("/api/v1/workflows", json={"name": name})
    assert response.status_code == 201, response.text
    workflow = response.json()
    return workflow, edit_lock_headers(client, "workflow", workflow["id"])


def _save_module(
    client, workflow: dict, headers: dict[str, str], module_type_id: str, name: str, settings: dict,
) -> None:
    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        headers=headers,
        json={
            "base_version": workflow["version"],
            "modules": [{
                "id": "module-1",
                "type_id": module_type_id,
                "name": name,
                "position": {"x": 0, "y": 0},
                "settings": settings,
            }],
            "connections": [],
        },
    )
    assert response.status_code == 200, response.text


def _create_watch_preset(client, name: str = "Watch revision", hidden_keys: list[str] | None = None) -> dict:
    response = client.post("/api/v1/presets", json={
        "name": name,
        "module_type_id": "watchfolder",
        "settings": {
            "path": "\\\\server\\share", "include": ".mov", "exclude": ".tmp",
            "wait_s": 30, "recursive": False,
        },
        "hidden_keys": hidden_keys or [],
    })
    assert response.status_code == 201, response.text
    return response.json()


def _update_watch_preset(client, preset: dict, hidden_keys: list[str] | None = None) -> None:
    response = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": preset["name"], "description": "",
        "settings": {
            "path": "\\\\server\\share", "include": ".mov", "exclude": ".tmp",
            "wait_s": 90, "recursive": True,
        },
        "locked_keys": [], "hidden_keys": hidden_keys or [],
    })
    assert response.status_code == 200, response.text


def _create_profile(client, name: str = "Quiet") -> dict:
    response = client.post("/api/v1/profiles", json={
        "module_type_id": "analyse", "kind": "digital_silence", "name": name,
        "values": {"threshold": "-60dB", "min_active": "1%", "window": "1s"},
    })
    assert response.status_code == 201, response.text
    return response.json()


def _profile_settings(profile_id: str) -> dict:
    return {"plan": [{
        "id": "check_1", "tool": "digital_silence",
        "profile": {"id": profile_id, "revision": 1}, "must_fail": "Nein",
    }]}


# TESTS
def test_fresh_workflow_has_no_notices(notices_api):
    _, client, _, _ = notices_api
    workflow, _ = _create_workflow(client, "Fresh")

    detail = client.get(f"/api/v1/workflows/{workflow['id']}")
    listing = client.get("/api/v1/workflows")

    assert detail.json()["notices"] == []
    assert next(item for item in listing.json() if item["id"] == workflow["id"])["notices"] == []


def test_changed_preset_is_listed_and_does_not_block_activation(notices_api):
    _, client, _, _ = notices_api
    preset = _create_watch_preset(client)
    workflow, headers = _create_workflow(client, "Changed preset")
    _save_module(client, workflow, headers, "watchfolder", "Watch", {
        "_preset": {"id": preset["id"], "revision": 1}, "path": "\\\\server\\share",
    })

    _update_watch_preset(client, preset)
    detail = client.get(f"/api/v1/workflows/{workflow['id']}")
    listing = client.get("/api/v1/workflows")
    listed = next(item for item in listing.json() if item["id"] == workflow["id"])
    expected_notice = [{
        "module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
    }]
    assert detail.json()["notices"] == expected_notice
    assert listed["notices"] == expected_notice

    activated = client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": True})
    assert activated.status_code == 200, activated.text
    assert activated.json()["issues"] == []


def test_stale_modules_use_issues_name_order(notices_api):
    _, client, _, _ = notices_api
    presets = [_create_watch_preset(client, name) for name in ("a", "B")]
    workflow, headers = _create_workflow(client, "Notice order")
    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        headers=headers,
        json={
            "base_version": workflow["version"],
            "modules": [
                {
                    "id": f"module-{preset['name']}",
                    "type_id": "watchfolder",
                    "name": preset["name"],
                    "position": {"x": index, "y": 0},
                    "settings": {
                        "_preset": {"id": preset["id"], "revision": 1},
                        "path": "\\\\server\\share",
                    },
                }
                for index, preset in enumerate(presets)
            ],
            "connections": [],
        },
    )
    assert response.status_code == 200, response.text
    for preset in presets:
        _update_watch_preset(client, preset)

    detail = client.get(f"/api/v1/workflows/{workflow['id']}")

    assert detail.json()["notices"] == [
        {"module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"]}
        for preset in sorted(presets, key=lambda item: item["name"])
    ]


def test_hidden_preset_reference_notice_is_filtered_for_non_admin(notices_api):
    app, client, db_engine, users = notices_api
    preset = _create_watch_preset(client, name="Hidden preset reference", hidden_keys=["_preset"])
    workflow, headers = _create_workflow(client, "Hidden preset reference")
    _save_module(client, workflow, headers, "watchfolder", preset["name"], {
        "_preset": {"id": preset["id"], "revision": 1}, "path": "\\\\server\\share",
    })
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', :workflow_id, :user_id, 'view')"
        ), {"workflow_id": workflow["id"], "user_id": users["guest"].id})
    _update_watch_preset(client, preset, hidden_keys=["_preset"])

    sign_in(app, users["guest"])
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == []
    sign_in(app, users["admin"])
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == [{
        "module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
    }]


def test_deleted_preset_is_a_notice(notices_api):
    _, client, _, _ = notices_api
    preset = _create_watch_preset(client)
    workflow, headers = _create_workflow(client, "Deleted preset")
    _save_module(client, workflow, headers, "watchfolder", "Watch", {
        "_preset": {"id": preset["id"], "revision": 1}, "path": "\\\\server\\share",
    })

    deleted = client.delete(f"/api/v1/presets/{preset['id']}")
    assert deleted.status_code == 204, deleted.text

    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == [{
        "module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
    }]


def test_changed_profile_is_a_notice(notices_api):
    _, client, _, _ = notices_api
    profile = _create_profile(client)
    workflow, headers = _create_workflow(client, "Changed profile")
    _save_module(client, workflow, headers, "analyse", "Analyse", _profile_settings(profile["id"]))

    updated = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"threshold": "-50dB", "min_active": "1%", "window": "1s"},
    })
    assert updated.status_code == 200, updated.text

    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == [{
        "module": "Analyse", "kind": "profile", "id": profile["id"], "name": profile["name"],
    }]


def test_deleted_profile_is_a_notice(notices_api):
    _, client, _, _ = notices_api
    profile = _create_profile(client)
    workflow, headers = _create_workflow(client, "Deleted profile")
    _save_module(client, workflow, headers, "analyse", "Analyse", _profile_settings(profile["id"]))

    deleted = client.delete(f"/api/v1/profiles/{profile['id']}")
    assert deleted.status_code == 204, deleted.text

    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == [{
        "module": "Analyse", "kind": "profile", "id": profile["id"], "name": profile["name"],
    }]


def test_hidden_profile_notice_is_filtered_only_for_non_admin(notices_api):
    app, client, db_engine, users = notices_api
    profile = _create_profile(client)
    profile_settings = _profile_settings(profile["id"])
    preset_response = client.post("/api/v1/presets", json={
        "name": "Hidden profile setting",
        "module_type_id": "analyse",
        "settings": profile_settings,
        "hidden_keys": ["plan"],
    })
    assert preset_response.status_code == 201, preset_response.text
    preset = preset_response.json()
    workflow, headers = _create_workflow(client, "Hidden profile")
    _save_module(client, workflow, headers, "analyse", "Analyse", {
        **profile_settings, "_preset": {"id": preset["id"], "revision": 1},
    })
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', :workflow_id, :user_id, 'view')"
        ), {"workflow_id": workflow["id"], "user_id": users["guest"].id})
    updated = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"threshold": "-50dB", "min_active": "1%", "window": "1s"},
    })
    assert updated.status_code == 200, updated.text

    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == [{
        "module": preset["name"], "kind": "profile", "id": profile["id"], "name": profile["name"],
    }]
    sign_in(app, users["guest"])
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == []



def test_changed_preset_and_profile_have_ordered_named_notices(notices_api):
    _, client, _, _ = notices_api
    profile = _create_profile(client, name="Quiet profile")
    profile_settings = _profile_settings(profile["id"])
    preset_response = client.post("/api/v1/presets", json={
        "name": "Analyse preset",
        "module_type_id": "analyse",
        "settings": profile_settings,
        "hidden_keys": [],
    })
    assert preset_response.status_code == 201, preset_response.text
    preset = preset_response.json()

    workflow, headers = _create_workflow(client, "Changed preset and profile")
    _save_module(client, workflow, headers, "analyse", "Analyse", {
        **profile_settings, "_preset": {"id": preset["id"], "revision": 1},
    })

    preset_update = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": preset["name"], "description": "",
        "settings": {
            "plan": [{
                "id": "check_1", "tool": "digital_silence",
                "profile": {"id": profile["id"], "revision": 1}, "must_fail": "Ja",
            }],
        },
        "locked_keys": [], "hidden_keys": [],
    })
    assert preset_update.status_code == 200, preset_update.text
    profile_update = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"threshold": "-50dB", "min_active": "1%", "window": "1s"},
    })
    assert profile_update.status_code == 200, profile_update.text

    notices = client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"]

    assert notices == [
        {"module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"]},
        {"module": preset["name"], "kind": "profile", "id": profile["id"], "name": profile["name"]},
    ]
