"""Tests for stale preset and profile notices on workflows."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from auth_helpers import create_test_user, create_users, edit_lock_headers, sign_in
from marathon.server.app import create_app
from marathon.server.db.workflow_checks import module_notices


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
        "values": {"tool": "digital_silence", "threshold": "-60dB", "window": "1s"},
    })
    assert response.status_code == 201, response.text
    return response.json()


def _profile_settings(profile_id: str) -> dict:
    return {"plan": [{
        "id": "check_1", "tool": "digital_silence",
        "profile": {"id": profile_id, "revision": 1},
    }]}


# TESTS
def test_unavailable_preset_and_profile_notices_follow_user_shares(notices_api):
    app, client, db_engine, users = notices_api
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "owner@workflow-notices.local")
        recipient = create_test_user(connection, "recipient@workflow-notices.local")

    preset = _create_watch_preset(client, "Unshared preset")
    profile = _create_profile(client, "Unshared profile")
    workflow, headers = _create_workflow(client, "Unavailable references")
    modules = [
        {
            "id": "preset-module", "type_id": "watchfolder", "name": "Watch",
            "position": {"x": 0, "y": 0},
            "settings": {
                "_preset": {"id": preset["id"], "revision": 1}, "path": "\\\\server\\share",
            },
        },
        {
            "id": "profile-module", "type_id": "analyse", "name": "Analyse",
            "position": {"x": 1, "y": 0}, "settings": _profile_settings(profile["id"]),
        },
    ]
    saved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", headers=headers, json={
        "base_version": workflow["version"], "modules": modules, "connections": [],
    })
    assert saved.status_code == 200, saved.text
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET owner_user_id = :owner_id WHERE id = :workflow_id"), {
            "owner_id": owner.id, "workflow_id": workflow["id"],
        })
        connection.execute(text("UPDATE presets SET owner_user_id = :owner_id WHERE id = :entry_id"), {
            "owner_id": owner.id, "entry_id": preset["id"],
        })
        connection.execute(text("UPDATE profiles SET owner_user_id = :owner_id WHERE id = :entry_id"), {
            "owner_id": owner.id, "entry_id": profile["id"],
        })
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', :workflow_id, :recipient_id, 'view')"
        ), {"workflow_id": workflow["id"], "recipient_id": recipient.id})

    route_payload = {"modules": [
        {"id": module["id"], "type_id": module["type_id"], "settings": module["settings"]}
        for module in modules
    ]}
    endpoint = f"/api/v1/workflows/{workflow['id']}/notices"
    sign_in(app, recipient)
    unavailable = client.post(endpoint, json=route_payload)
    assert unavailable.status_code == 200, unavailable.text
    assert unavailable.json() == {"modules": {
        "preset-module": [{
            "kind": "preset", "id": preset["id"], "name": preset["name"],
            "current_revision": None, "deleted": False, "unavailable": True,
        }],
        "profile-module": [{
            "kind": "profile", "id": profile["id"], "name": profile["name"],
            "current_revision": None, "deleted": False, "unavailable": True,
        }],
    }}
    listed = next(
        item for item in client.get("/api/v1/workflows").json() if item["id"] == workflow["id"]
    )
    assert listed["notices"] == [
        {"module": "Analyse", "kind": "profile", "id": profile["id"], "name": profile["name"],
         "current_revision": None, "deleted": False, "unavailable": True},
        {"module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
         "current_revision": None, "deleted": False, "unavailable": True},
    ]

    with db_engine.begin() as connection:
        for object_type, entry in (("preset", preset), ("profile", profile)):
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES (:object_type, :object_id, :recipient_id, 'use')"
            ), {"object_type": object_type, "object_id": entry["id"], "recipient_id": recipient.id})
    shared_to_recipient = client.post(endpoint, json=route_payload)
    assert shared_to_recipient.json() == {"modules": {"preset-module": [], "profile-module": []}}

    with db_engine.begin() as connection:
        connection.execute(text(
            "DELETE FROM object_shares WHERE object_type IN ('preset', 'profile') "
            "AND object_id IN (:preset_id, :profile_id)"
        ), {"preset_id": preset["id"], "profile_id": profile["id"]})
        for object_type, entry in (("preset", preset), ("profile", profile)):
            connection.execute(text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES (:object_type, :object_id, NULL, 'use')"
            ), {"object_type": object_type, "object_id": entry["id"]})
    shared_to_all = client.post(endpoint, json=route_payload)
    assert shared_to_all.json() == {"modules": {"preset-module": [], "profile-module": []}}

    with db_engine.begin() as connection:
        connection.execute(text(
            "DELETE FROM object_shares WHERE object_type IN ('preset', 'profile') "
            "AND object_id IN (:preset_id, :profile_id)"
        ), {"preset_id": preset["id"], "profile_id": profile["id"]})
    sign_in(app, users["admin"])
    admin_notices = client.post(endpoint, json=route_payload)
    assert admin_notices.status_code == 200, admin_notices.text
    assert admin_notices.json() == {"modules": {"preset-module": [], "profile-module": []}}
    with db_engine.connect() as connection:
        assert module_notices(connection, [
            {"id": module["id"], "type_id": module["type_id"], "settings": module["settings"]}
            for module in modules
        ]) == {"preset-module": [], "profile-module": []}

    _update_watch_preset(client, preset)
    updated_profile = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert updated_profile.status_code == 200, updated_profile.text

    sign_in(app, recipient)
    stale_unavailable = client.post(endpoint, json=route_payload)
    assert stale_unavailable.status_code == 200, stale_unavailable.text
    assert all(
        notice["unavailable"] is True and notice["current_revision"] is None
        for notices in stale_unavailable.json()["modules"].values()
        for notice in notices
    )
    sign_in(app, users["admin"])
    admin_stale = client.post(endpoint, json=route_payload)
    assert admin_stale.json() == {"modules": {
        "preset-module": [{
            "kind": "preset", "id": preset["id"], "name": preset["name"],
            "current_revision": 2, "deleted": False, "unavailable": False,
        }],
        "profile-module": [{
            "kind": "profile", "id": profile["id"], "name": profile["name"],
            "current_revision": 2, "deleted": False, "unavailable": False,
        }],
    }}
    with db_engine.connect() as connection:
        no_user_notices = module_notices(connection, [
            {"id": module["id"], "type_id": module["type_id"], "settings": module["settings"]}
            for module in modules
        ])
    no_user_entries = [notice for notices in no_user_notices.values() for notice in notices]
    assert {notice["kind"] for notice in no_user_entries} == {"preset", "profile"}
    assert all(notice["unavailable"] is False for notice in no_user_entries)

    sign_in(app, users["admin"])
    assert client.delete(f"/api/v1/presets/{preset['id']}").status_code == 204
    assert client.delete(f"/api/v1/profiles/{profile['id']}").status_code == 204
    sign_in(app, recipient)
    deleted = client.post(endpoint, json=route_payload)
    assert deleted.json() == {"modules": {
        "preset-module": [{
            "kind": "preset", "id": preset["id"], "name": preset["name"],
            "current_revision": None, "deleted": True, "unavailable": False,
        }],
        "profile-module": [{
            "kind": "profile", "id": profile["id"], "name": profile["name"],
            "current_revision": None, "deleted": True, "unavailable": False,
        }],
    }}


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
        "current_revision": 2, "deleted": False, "unavailable": False,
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
        {"module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
         "current_revision": 2, "deleted": False, "unavailable": False}
        for preset in sorted(presets, key=lambda item: item["name"])
    ]


def test_hidden_preset_reference_notice_is_not_filtered_for_non_admin(notices_api):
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
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :preset_id, :user_id, 'use')"
        ), {"preset_id": preset["id"], "user_id": users["guest"].id})
    _update_watch_preset(client, preset, hidden_keys=["_preset"])

    expected = [{
        "module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
        "current_revision": 2, "deleted": False, "unavailable": False,
    }]
    sign_in(app, users["guest"])
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == expected
    assert next(
        item for item in client.get("/api/v1/workflows").json() if item["id"] == workflow["id"]
    )["notices"] == expected
    assert client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
        "modules": [{
            "id": "module-1", "type_id": "watchfolder",
            "settings": {"_preset": {"id": preset["id"], "revision": 1}},
        }],
    }).json()["modules"]["module-1"] == [{
        "kind": "preset", "id": preset["id"], "name": preset["name"],
        "current_revision": 2, "deleted": False,
        "unavailable": False,
    }]
    sign_in(app, users["admin"])
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == expected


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
        "current_revision": None, "deleted": True, "unavailable": False,
    }]


def test_changed_profile_is_a_notice(notices_api):
    _, client, _, _ = notices_api
    profile = _create_profile(client)
    workflow, headers = _create_workflow(client, "Changed profile")
    _save_module(client, workflow, headers, "analyse", "Analyse", _profile_settings(profile["id"]))

    updated = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert updated.status_code == 200, updated.text

    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == [{
        "module": "Analyse", "kind": "profile", "id": profile["id"], "name": profile["name"],
        "current_revision": 2, "deleted": False, "unavailable": False,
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
        "current_revision": None, "deleted": True, "unavailable": False,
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
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :preset_id, :user_id, 'use')"
        ), {"preset_id": preset["id"], "user_id": users["guest"].id})
    updated = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert updated.status_code == 200, updated.text

    expected = [{
        "module": preset["name"], "kind": "profile", "id": profile["id"], "name": profile["name"],
        "current_revision": 2, "deleted": False, "unavailable": False,
    }]
    route_payload = {"modules": [{
        "id": "module-1", "type_id": "analyse",
        "settings": {
            **profile_settings, "_preset": {"id": preset["id"], "revision": 1},
        },
    }]}
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == expected
    assert client.post(f"/api/v1/workflows/{workflow['id']}/notices", json=route_payload).json()["modules"]["module-1"] == [{
        "kind": "profile", "id": profile["id"], "name": profile["name"],
        "current_revision": 2, "deleted": False,
        "unavailable": False,
    }]
    sign_in(app, users["guest"])
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"] == []
    assert client.post(f"/api/v1/workflows/{workflow['id']}/notices", json=route_payload).json()["modules"]["module-1"] == []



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
                "profile": {"id": profile["id"], "revision": 1},
            }],
        },
        "locked_keys": [], "hidden_keys": [],
    })
    assert preset_update.status_code == 200, preset_update.text
    profile_update = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert profile_update.status_code == 200, profile_update.text

    notices = client.get(f"/api/v1/workflows/{workflow['id']}").json()["notices"]

    assert notices == [
        {"module": preset["name"], "kind": "preset", "id": preset["id"], "name": preset["name"],
         "current_revision": 2, "deleted": False, "unavailable": False},
        {"module": preset["name"], "kind": "profile", "id": profile["id"], "name": profile["name"],
         "current_revision": 2, "deleted": False, "unavailable": False},
    ]



def test_module_notices_route_reports_ordered_stale_refs_and_unknown_modules(notices_api):
    _, client, db_engine, _ = notices_api
    profile = _create_profile(client, name="Profile revision")
    profile_settings = _profile_settings(profile["id"])
    preset_response = client.post("/api/v1/presets", json={
        "name": "Preset revision",
        "module_type_id": "analyse",
        "settings": profile_settings,
        "hidden_keys": [],
    })
    assert preset_response.status_code == 201, preset_response.text
    preset = preset_response.json()
    workflow, _ = _create_workflow(client, "Module notices")

    preset_update = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": preset["name"], "description": "",
        "settings": {"plan": [{
            "id": "check_1", "tool": "digital_silence",
            "profile": {"id": profile["id"], "revision": 1},
        }]},
        "locked_keys": [], "hidden_keys": [],
    })
    assert preset_update.status_code == 200, preset_update.text
    profile_update = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert profile_update.status_code == 200, profile_update.text

    response = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
        "modules": [
            {
                "id": "module-stale", "type_id": "analyse",
                "settings": {
                    **profile_settings,
                    "_preset": {"id": preset["id"], "revision": 1},
                },
            },
            {"id": "module-fresh", "type_id": "analyse", "settings": {}},
        ],
    })
    assert response.status_code == 200, response.text
    assert response.json() == {"modules": {
        "module-stale": [
            {
                "kind": "preset", "id": preset["id"], "name": preset["name"],
                "current_revision": 2, "deleted": False,
                "unavailable": False,
            },
            {
                "kind": "profile", "id": profile["id"], "name": profile["name"],
                "current_revision": 2, "deleted": False,
                "unavailable": False,
            },
        ],
        "module-fresh": [],
    }}

    unknown_type = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
        "modules": [{"id": "module-unknown", "type_id": "missing-type", "settings": {}}],
    })
    assert unknown_type.status_code == 200, unknown_type.text
    assert unknown_type.json() == {"modules": {"module-unknown": []}}

    with db_engine.connect() as connection:
        assert module_notices(connection, [{
            "id": "module-malformed", "type_id": "watchfolder", "settings": [],
        }]) == {"module-malformed": []}


def test_module_notices_reports_missing_preset_revision_as_deleted(notices_api):
    _, client, _, _ = notices_api
    preset = _create_watch_preset(client)
    workflow, _ = _create_workflow(client, "Missing preset revision")

    response = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
        "modules": [{
            "id": "module-1", "type_id": "watchfolder",
            "settings": {"_preset": {"id": preset["id"], "revision": 99}},
        }],
    })

    assert response.status_code == 200, response.text
    assert response.json() == {"modules": {"module-1": [{
        "kind": "preset", "id": preset["id"], "name": preset["name"],
        "current_revision": None, "deleted": True,
        "unavailable": False,
    }]}}


def test_module_notices_route_validates_modules_and_workflow_access(notices_api):
    app, client, _, users = notices_api
    workflow, _ = _create_workflow(client, "Notice validation")
    endpoint = f"/api/v1/workflows/{workflow['id']}/notices"

    empty = client.post(endpoint, json={"modules": []})
    assert empty.status_code == 422
    duplicate = client.post(endpoint, json={"modules": [
        {"id": "same", "type_id": "watchfolder", "settings": {}},
        {"id": "same", "type_id": "watchfolder", "settings": {}},
    ]})
    assert duplicate.status_code == 422
    assert duplicate.json()["detail"] == "Modul-ID doppelt: same"

    missing = client.post("/api/v1/workflows/unknown-workflow/notices", json={
        "modules": [{"id": "module-1", "type_id": "watchfolder", "settings": {}}],
    })
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Workflow nicht gefunden"

    sign_in(app, users["guest"])
    denied_read = client.get(f"/api/v1/workflows/{workflow['id']}")
    denied_notices = client.post(endpoint, json={
        "modules": [{"id": "module-1", "type_id": "watchfolder", "settings": {}}],
    })
    assert (denied_notices.status_code, denied_notices.json()) == (
        denied_read.status_code, denied_read.json(),
    )


def test_workflow_notices_are_the_module_notice_projection(notices_api):
    _, client, _, _ = notices_api
    profile = _create_profile(client, name="Projection profile")
    profile_settings = _profile_settings(profile["id"])
    preset_response = client.post("/api/v1/presets", json={
        "name": "Projection preset", "module_type_id": "analyse",
        "settings": profile_settings, "hidden_keys": [],
    })
    assert preset_response.status_code == 201, preset_response.text
    preset = preset_response.json()
    settings = {**profile_settings, "_preset": {"id": preset["id"], "revision": 1}}
    workflow, headers = _create_workflow(client, "Notice projection")
    _save_module(client, workflow, headers, "analyse", "Analyse", settings)

    preset_update = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": preset["name"], "description": "", "settings": profile_settings,
        "locked_keys": [], "hidden_keys": [],
    })
    profile_update = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert preset_update.status_code == profile_update.status_code == 200

    route_response = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
        "modules": [{"id": "module-1", "type_id": "analyse", "settings": settings}],
    })
    route_notices = route_response.json()["modules"]["module-1"]
    graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph").json()
    module_name = graph["modules"][0]["name"]
    notice_keys = ("kind", "id", "name", "current_revision", "deleted", "unavailable")
    projected = [{"module": module_name, **{key: item[key] for key in notice_keys}} for item in route_notices]
    detail = client.get(f"/api/v1/workflows/{workflow['id']}").json()
    listing = next(item for item in client.get("/api/v1/workflows").json() if item["id"] == workflow["id"])

    assert route_response.status_code == 200, route_response.text
    assert [(item["current_revision"], item["deleted"], item["unavailable"]) for item in projected] == [
        (2, False, False), (2, False, False),
    ]
    assert detail["notices"] == projected
    assert listing["notices"] == projected


def test_profile_notices_keep_schema_order_and_deduplicate_ids(notices_api):
    _, client, db_engine, _ = notices_api
    first = _create_profile(client, name="First profile")
    second = _create_profile(client, name="Second profile")
    for profile in (first, second):
        updated = client.put(f"/api/v1/profiles/{profile['id']}", json={
            "name": profile["name"],
            "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
        })
        assert updated.status_code == 200, updated.text
    settings = {"plan": [
        {"id": "check_1", "tool": "digital_silence", "profile": {"id": first["id"], "revision": 1}},
        {"id": "check_2", "tool": "digital_silence", "profile": {"id": second["id"], "revision": 1}},
        {"id": "check_3", "tool": "digital_silence", "profile": {"id": first["id"], "revision": 1}},
    ]}

    with db_engine.connect() as connection:
        notices = module_notices(connection, [{"id": "ordered", "type_id": "analyse", "settings": settings}])

    assert [(notice["kind"], notice["id"]) for notice in notices["ordered"]] == [
        ("profile", first["id"]), ("profile", second["id"]),
    ]


def test_profile_notice_remains_when_another_reference_is_current(notices_api):
    _, client, db_engine, _ = notices_api
    profile = _create_profile(client, name="Mixed revision profile")
    updated = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": {"tool": "digital_silence", "threshold": "-50dB", "window": "1s"},
    })
    assert updated.status_code == 200, updated.text
    settings = {"plan": [
        {"id": "check_old", "tool": "digital_silence", "profile": {"id": profile["id"], "revision": 1}},
        {"id": "check_current", "tool": "digital_silence", "profile": {"id": profile["id"], "revision": 2}},
    ]}

    with db_engine.connect() as connection:
        notices = module_notices(connection, [{"id": "mixed", "type_id": "analyse", "settings": settings}])

    assert notices["mixed"] == [{
        "kind": "profile", "id": profile["id"], "name": profile["name"],
        "current_revision": 2, "deleted": False,
        "unavailable": False,
    }]


def test_invalid_preset_reference_shapes_are_ignored(notices_api):
    _, _, db_engine, _ = notices_api
    modules = [
        {"id": "bool", "type_id": "watchfolder", "settings": {"_preset": True}},
        {"id": "zero", "type_id": "watchfolder", "settings": {"_preset": 0}},
        {"id": "string", "type_id": "watchfolder", "settings": {"_preset": "preset-id"}},
    ]

    with db_engine.connect() as connection:
        notices = module_notices(connection, modules)

    assert notices == {"bool": [], "zero": [], "string": []}


def test_module_notice_query_count_does_not_grow_with_module_count(notices_api):
    _, _, db_engine, _ = notices_api

    def query_count(module_count: int) -> int:
        modules = [{
            "id": f"module-{index}", "type_id": "analyse",
            "settings": {
                "_preset": {"id": f"missing-preset-{index}", "revision": 1},
                "plan": [{
                    "id": "check_1", "tool": "digital_silence",
                    "profile": {"id": f"missing-profile-{index}", "revision": 1},
                }],
            },
        } for index in range(module_count)]
        statements = []
        with db_engine.connect() as connection:
            def record_statement(conn, cursor, statement, parameters, context, executemany):
                statements.append(statement)
            event.listen(connection, "before_cursor_execute", record_statement)
            try:
                module_notices(connection, modules)
            finally:
                event.remove(connection, "before_cursor_execute", record_statement)
        return len(statements)

    assert query_count(1) == query_count(40) == 2


def test_notice_route_checks_workflow_access_before_evaluating_modules(notices_api, monkeypatch):
    from marathon.server.api import workflows as workflows_api

    app, client, _, users = notices_api
    workflow, _ = _create_workflow(client, "Notice access order")
    sign_in(app, users["guest"])
    monkeypatch.setattr(
        workflows_api, "module_notices",
        lambda *args, **kwargs: pytest.fail("notice evaluation ran before access was checked"),
    )

    response = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
        "modules": [{"id": "module-1", "type_id": "watchfolder", "settings": {}}],
    })

    assert response.status_code == 404
    assert response.json()["detail"] == "Workflow nicht gefunden"


def test_notice_route_uses_only_read_queries(notices_api):
    _, client, db_engine, _ = notices_api
    workflow, _ = _create_workflow(client, "Read-only notices")
    statements = []

    def record_statement(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.lstrip().split(None, 1)[0].upper())

    event.listen(db_engine, "before_cursor_execute", record_statement)
    try:
        response = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
            "modules": [{"id": "module-1", "type_id": "watchfolder", "settings": {}}],
        })
    finally:
        event.remove(db_engine, "before_cursor_execute", record_statement)

    assert response.status_code == 200, response.text
    assert not set(statements) & {"INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE"}


def test_notice_route_accepts_up_to_500_modules(notices_api):
    _, client, _, _ = notices_api
    workflow, _ = _create_workflow(client, "Notice module limit")
    endpoint = f"/api/v1/workflows/{workflow['id']}/notices"

    accepted = client.post(endpoint, json={"modules": [
        {"id": f"module-{index}", "type_id": "watchfolder", "settings": {}}
        for index in range(500)
    ]})
    rejected = client.post(endpoint, json={"modules": [
        {"id": f"module-{index}", "type_id": "watchfolder", "settings": {}}
        for index in range(501)
    ]})

    assert accepted.status_code == 200, accepted.text
    assert len(accepted.json()["modules"]) == 500
    assert rejected.status_code == 422




def test_unknown_module_type_has_no_preset_notice(notices_api, monkeypatch):
    from marathon.server.db import workflow_checks

    _, client, db_engine, _ = notices_api
    stale_preset = _create_watch_preset(client, name="Unknown module stale preset")
    _update_watch_preset(client, stale_preset)
    deleted_preset = _create_watch_preset(client, name="Unknown module deleted preset")
    deleted = client.delete(f"/api/v1/presets/{deleted_preset['id']}")
    assert deleted.status_code == 204, deleted.text
    profile = _create_profile(client, name="Unknown module profile")
    workflow, _ = _create_workflow(client, "Unknown module notice")
    statements = []

    monkeypatch.setattr(
        workflow_checks, "module_profile_refs",
        lambda *args: pytest.fail("profile references were checked for an unknown module"),
    )

    def record_statement(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(db_engine, "before_cursor_execute", record_statement)
    try:
        response = client.post(f"/api/v1/workflows/{workflow['id']}/notices", json={
            "modules": [
                {
                    "id": "m-stale", "type_id": "missing-type",
                    "settings": {
                        "_preset": {"id": stale_preset["id"], "revision": 1},
                        **_profile_settings(profile["id"]),
                    },
                },
                {
                    "id": "m-deleted", "type_id": "missing-type",
                    "settings": {"_preset": {"id": deleted_preset["id"], "revision": 1}},
                },
            ],
        })
    finally:
        event.remove(db_engine, "before_cursor_execute", record_statement)

    assert response.status_code == 200, response.text
    assert response.json() == {"modules": {"m-stale": [], "m-deleted": []}}
    assert not any("from presets as preset" in statement.casefold() for statement in statements)
