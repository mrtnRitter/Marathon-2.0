"""Locked preset settings retain valid newer profile revisions only."""

# IMPORTS
import pytest
from fastapi.testclient import TestClient

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def profile_lock_api(db_engine):
    """Provide an admin client and two analysis profiles."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", email_domain="locked-profile.local")
    app = create_app(engine=db_engine, sync_catalog=True)
    sign_in(app, users["admin"])
    with TestClient(app) as client:
        profiles = [
            _create_profile(client, "Locked profile"),
            _create_profile(client, "Other profile", threshold="-45dB"),
        ]
        yield client, profiles


# FUNC
def _profile_values(threshold: str = "-60dB") -> dict:
    return {"tool": "digital_silence", "threshold": threshold, "window": "1s"}


def _create_profile(client, name: str, *, threshold: str = "-60dB") -> dict:
    response = client.post("/api/v1/profiles", json={
        "module_type_id": "analyse",
        "kind": "digital_silence",
        "name": name,
        "values": _profile_values(threshold),
    })
    assert response.status_code == 201, response.text
    return response.json()


def _create_preset(client, profile: dict, *, hidden: bool = False, profile_revision: int = 1) -> dict:
    response = client.post("/api/v1/presets", json={
        "name": "Locked analysis plan",
        "module_type_id": "analyse",
        "settings": {"plan": [{
            "id": "check_1",
            "tool": "digital_silence",
            "profile": {"id": profile["id"], "revision": profile_revision},
        }]},
        "locked_keys": [] if hidden else ["plan"],
        "hidden_keys": ["plan"] if hidden else [],
    })
    assert response.status_code == 201, response.text
    return response.json()


def _save_graph(client, preset: dict, plan: list[dict]) -> dict:
    created = client.post("/api/v1/workflows", json={"name": "Locked profile graph"})
    assert created.status_code == 201, created.text
    workflow = created.json()
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        headers=edit_lock_headers(client, "workflow", workflow["id"]),
        json={
            "base_version": workflow["version"],
            "modules": [{
                "id": "analyse",
                "type_id": "analyse",
                "name": "Analyse",
                "position": {"x": 0, "y": 0},
                "settings": {
                    "_preset": {"id": preset["id"], "revision": 1},
                    "plan": plan,
                },
            }],
            "connections": [],
        },
    )
    assert saved.status_code == 200, saved.text
    return saved.json()["modules"][0]["settings"]


def _plan_row(profile_id: str, revision: int, row_id: str = "check_1") -> dict:
    return {
        "id": row_id,
        "tool": "digital_silence",
        "profile": {"id": profile_id, "revision": revision},
    }


# TESTS
def test_locked_profile_keeps_existing_higher_revision(profile_lock_api):
    client, (profile, _) = profile_lock_api
    changed = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": _profile_values("-50dB"),
    })
    assert changed.status_code == 200, changed.text
    preset = _create_preset(client, profile)

    settings = _save_graph(client, preset, [_plan_row(profile["id"], 2)])

    assert settings["plan"][0]["profile"] == {"id": profile["id"], "revision": 2}


def test_locked_profile_overwrites_different_profile_id(profile_lock_api):
    client, (profile, other_profile) = profile_lock_api
    preset = _create_preset(client, profile)

    settings = _save_graph(client, preset, [_plan_row(other_profile["id"], 1)])

    assert settings["plan"][0]["profile"] == {"id": profile["id"], "revision": 1}


def test_locked_profile_overwrites_older_revision(profile_lock_api):
    client, (profile, _) = profile_lock_api
    changed = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": _profile_values("-50dB"),
    })
    assert changed.status_code == 200, changed.text
    preset = _create_preset(client, profile, profile_revision=2)

    settings = _save_graph(client, preset, [_plan_row(profile["id"], 1)])

    assert settings["plan"][0]["profile"] == {"id": profile["id"], "revision": 2}


@pytest.mark.parametrize("incoming_row_id", ["replacement_check", "alternate_check"])
def test_locked_rows_keep_newer_profile_but_restore_other_cells(profile_lock_api, incoming_row_id):
    client, (profile, other_profile) = profile_lock_api
    changed = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": _profile_values("-50dB"),
    })
    assert changed.status_code == 200, changed.text
    preset = _create_preset(client, profile)
    incoming = _plan_row(profile["id"], 2, row_id=incoming_row_id)

    settings = _save_graph(client, preset, [incoming, _plan_row(other_profile["id"], 1, row_id="new_check")])

    assert settings["plan"] == [_plan_row(profile["id"], 2)]


def test_hidden_profile_setting_does_not_keep_newer_revision(profile_lock_api):
    client, (profile, _) = profile_lock_api
    changed = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": profile["name"],
        "values": _profile_values("-50dB"),
    })
    assert changed.status_code == 200, changed.text
    preset = _create_preset(client, profile, hidden=True)

    settings = _save_graph(client, preset, [_plan_row(profile["id"], 2)])

    assert settings["plan"][0]["profile"] == {"id": profile["id"], "revision": 1}
