"""Profile API and workflow reference integration tests."""

# IMPORTS
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.workflow_checks import workflow_issues
from marathon.server.engine.flow import load_graph
from marathon.server.engine.jobs import create_job


# FIXTURES
@pytest.fixture
def profile_api(db_engine):
    """Provide synchronized module types and profile API user sessions."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "recipient", "reader", email_domain="profile-test.local")
    app = create_app(engine=db_engine, sync_catalog=True)
    sign_in(app, users["admin"])
    with TestClient(app) as client:
        yield app, client, db_engine, users


# FUNC
def _as_user(app, user: AuthUser) -> None:
    app.dependency_overrides.clear()
    app.dependency_overrides[current_user] = lambda: user


def _profile_values(threshold: str = "-60dB") -> dict:
    return {"tool": "digital_silence", "threshold": threshold, "window": "1s"}


def _create_profile(client, name: str = "Quiet") -> dict:
    response = client.post("/api/v1/profiles", json={
        "module_type_id": "analyse", "kind": "digital_silence", "name": name,
        "values": _profile_values(),
    })
    assert response.status_code == 201, response.text
    return response.json()


def _create_analysis_preset(client, name: str, plan: list[dict]) -> dict:
    standards = client.get("/api/v1/presets", params={"module_type_id": "analyse"})
    assert standards.status_code == 200, standards.text
    standard = next(item for item in standards.json()["presets"] if item["is_standard"])
    response = client.post("/api/v1/presets", json={
        "name": name, "module_type_id": "analyse", "base_preset_id": standard["id"],
        "settings": {"plan": plan},
    })
    assert response.status_code == 201, response.text
    return response.json()


def _save_workflow_with_preset(client, name: str, preset: dict, plan: list[dict]) -> dict:
    created = client.post("/api/v1/workflows", json={"name": name})
    assert created.status_code == 201, created.text
    workflow = created.json()
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    graph = client.put(f"/api/v1/workflows/{workflow['id']}/graph", headers=headers, json={
        "base_version": workflow["version"],
        "modules": [{
            "id": "analyse", "type_id": "analyse", "name": "Analyse",
            "position": {"x": 0, "y": 0},
            "settings": {
                "_preset": {"id": preset["id"], "revision": preset["revision"]},
                "plan": plan,
            },
        }],
        "connections": [],
    })
    assert graph.status_code == 200, graph.text
    return workflow


def _create_workflow_with_profile(client, profile_id: str) -> dict:
    plan = [{"id": "check_1", "tool": "digital_silence", "profile": {"id": profile_id, "revision": 1}}]
    preset = _create_analysis_preset(client, "Profile revision preset", plan)
    return _save_workflow_with_preset(client, "Profile revision reader", preset, plan)


# TESTS
def test_validate_profile_accepts_normalized_values_without_writing(profile_api, monkeypatch):
    app, client, db_engine, users = profile_api
    _as_user(app, users["owner"])

    def fail_notify(_connection):
        pytest.fail("Profile validation must not publish a live event")

    monkeypatch.setattr("marathon.server.db.profile_writes._notify_profiles", fail_notify)
    response = client.post("/api/v1/profiles/validate", json={
        "module_type_id": "analyse", "kind": "digital_silence",
        "values": _profile_values() | {"tool": "ignored"},
    })

    assert (response.status_code, response.json()) == (200, {"errors": {}})
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM profiles")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM profile_revisions")).scalar_one() == 0


@pytest.mark.parametrize(("values", "errors"), [
    (_profile_values("not-a-level"), {"threshold": "Ungültiger Wert"}),
    (_profile_values() | {"window": 1}, {"window": "Ungültiger Wert"}),
])
def test_validate_profile_returns_same_field_errors_as_create(profile_api, values, errors):
    _, client, _, _ = profile_api
    payload = {"module_type_id": "analyse", "kind": "digital_silence", "values": values}

    checked = client.post("/api/v1/profiles/validate", json=payload)
    created = client.post("/api/v1/profiles", json=payload | {"name": "Invalid"})

    assert (checked.status_code, checked.json()) == (200, {"errors": errors})
    assert created.status_code == 422
    assert created.json()["errors"] == errors


@pytest.mark.parametrize(("module_type_id", "kind"), [
    ("analyse", "unknown"), ("unknown", "digital_silence"),
])
def test_validate_profile_rejects_unknown_module_or_kind(profile_api, module_type_id, kind):
    _, client, _, _ = profile_api
    response = client.post("/api/v1/profiles/validate", json={
        "module_type_id": module_type_id, "kind": kind, "values": {},
    })

    assert (response.status_code, response.json()) == (422, {
        "detail": f"Unbekannte Profilart: {kind}", "errors": {},
    })


def test_validate_profile_requires_sign_in(profile_api):
    app, client, _, _ = profile_api
    app.dependency_overrides.clear()
    response = client.post("/api/v1/profiles/validate", json={
        "module_type_id": "analyse", "kind": "digital_silence", "values": {},
    })

    assert (response.status_code, response.json()) == (401, {"detail": "Nicht angemeldet"})


def test_profile_create_update_permissions_and_validation(profile_api):
    app, client, _, users = profile_api
    _as_user(app, users["owner"])
    created = _create_profile(client)
    assert created["name"] == "Quiet" and created["revision"] == 1

    duplicate = client.post("/api/v1/profiles", json={
        "module_type_id": "analyse", "kind": "digital_silence", "name": " quiet ",
        "values": _profile_values(),
    })
    assert (duplicate.status_code, duplicate.json()) == (422, {"detail": "Name bereits vergeben: quiet", "errors": {}})

    invalid = client.post("/api/v1/profiles", json={
        "module_type_id": "analyse", "kind": "digital_silence", "name": "Invalid",
        "values": _profile_values("not-a-level"),
    })
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Schwelle: Ungültiger Wert", "errors": {"threshold": "Ungültiger Wert"}}

    _as_user(app, users["recipient"])
    forbidden = client.put(f"/api/v1/profiles/{created['id']}", json={
        "name": "Changed", "values": _profile_values(),
    })
    assert (forbidden.status_code, forbidden.json()) == (403, {"detail": "Nur für Besitzer oder Admins"})

    _as_user(app, users["owner"])
    invalid_share = client.put(f"/api/v1/access/profile/{created['id']}/shares", json={
        "shares": [{"user_id": users["recipient"].id, "access": "edit"}],
    })
    assert (invalid_share.status_code, invalid_share.json()) == (422, {"detail": "Ungültige Freigabestufe: edit"})
    unsupported = client.get(f"/api/v1/access/profile/{created['id']}/events")
    assert (unsupported.status_code, unsupported.json()) == (404, {"detail": "Unbekannter Objekttyp"})


def test_profile_sharing_list_refs_and_read_only_access(profile_api):
    app, client, _, users = profile_api
    _as_user(app, users["owner"])
    profile = _create_profile(client, "Shared")
    shared = client.put(f"/api/v1/access/profile/{profile['id']}/shares", json={
        "shares": [{"user_id": users["recipient"].id, "access": "use"}],
    })
    assert shared.status_code == 200, shared.text

    _as_user(app, users["recipient"])
    listed = client.get("/api/v1/profiles", params={"module_type_id": "analyse"})
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["profiles"]] == [profile["id"]]
    assert listed.json()["profiles"][0]["can_edit"] is False
    assert listed.json()["profiles"][0]["can_derive"] is False
    assert listed.json()["profiles"][0]["can_share"] is False
    assert "can_reshare" not in listed.json()["profiles"][0]
    denied = client.put(f"/api/v1/profiles/{profile['id']}", json={
        "name": "Changed", "values": _profile_values(),
    })
    assert denied.status_code == 403

    denied_shares = client.get(f"/api/v1/access/profile/{profile['id']}/shares")
    assert (denied_shares.status_code, denied_shares.json()) == (
        403, {"detail": "Keine Berechtigung für dieses Profil"},
    )

    refs = client.get("/api/v1/profiles/refs", params={"ids": profile["id"]})
    assert refs.status_code == 200, refs.text
    assert refs.json() == {"refs": {profile["id"]: {
        "name": "Shared", "kind": "digital_silence", "module_type_id": "analyse",
        "current_revision": 1, "deleted": False,
    }}}
    assert client.get("/api/v1/profiles/refs", params={"ids": ""}).json() == {"refs": {}}
    too_many = client.get("/api/v1/profiles/refs", params={"ids": ",".join(f"p-{index}" for index in range(201))})
    assert (too_many.status_code, too_many.json()) == (422, {"detail": "Zu viele Kennungen"})


def test_new_profile_is_shared_resolved_and_dispatched(profile_api):
    app, client, db_engine, users = profile_api
    _as_user(app, users["owner"])
    profile = _create_profile(client, "Dispatch silence")
    profile_share = client.put(f"/api/v1/access/profile/{profile['id']}/shares", json={
        "shares": [{"user_id": users["recipient"].id, "access": "use"}],
    })
    assert profile_share.status_code == 200, profile_share.text

    plan = [{"id": "check_1", "tool": "digital_silence",
             "profile": {"id": profile["id"], "revision": 1}}]
    _as_user(app, users["admin"])
    preset = _create_analysis_preset(client, "Dispatch silence preset", plan)
    preset_share = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
        "shares": [{"user_id": users["recipient"].id, "access": "use"}],
    })
    assert preset_share.status_code == 200, preset_share.text

    _as_user(app, users["recipient"])
    listed = client.get("/api/v1/profiles", params={"module_type_id": "analyse"})
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["profiles"]] == [profile["id"]]
    revision = client.get(f"/api/v1/profiles/{profile['id']}/revisions/1")
    assert revision.status_code == 200, revision.text
    assert revision.json()["values"] == profile["values"]
    workflow = _save_workflow_with_preset(client, "Dispatch shared profile", preset, plan)

    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO workers (id, name, status, capabilities) "
            "VALUES ('profile-dispatch-worker', 'Profile dispatch worker', 'ready', :capabilities)"
        ).bindparams(bindparam("capabilities", type_=JSONB)), {"capabilities": ["analyse"]})
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, metadata, "
            "from_module_id, from_output_id, attempts, wait_until, list_position) "
            "VALUES ('profile-dispatch-asset', :workflow_id, 'silence.mov', 'in_progress', 'analyse', "
            "'waiting', '{}'::jsonb, NULL, NULL, 0, NULL, 1)"
        ), {"workflow_id": workflow["id"]})
        graph = load_graph(connection, workflow["id"])
        job_id = create_job(
            connection, "profile-dispatch-asset", graph, "profile-dispatch-worker", datetime.now(timezone.utc), 15,
        )
        job_settings = connection.execute(
            text("SELECT settings FROM jobs WHERE id = :job_id"), {"job_id": job_id},
        ).scalar_one()
    assert job_settings["_profiles"][profile["id"]] == {
        "name": "Dispatch silence", "revision": 1, "values": profile["values"],
    }


def test_profile_revision_is_readable_through_shared_workflow(profile_api):
    app, client, db_engine, users = profile_api
    _as_user(app, users["owner"])
    profile = _create_profile(client, "Workflow only")
    _as_user(app, users["admin"])
    workflow = _create_workflow_with_profile(client, profile["id"])
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', :workflow_id, :user_id, 'view')"
        ), {"workflow_id": workflow["id"], "user_id": users["reader"].id})

    _as_user(app, users["reader"])
    revision = client.get(f"/api/v1/profiles/{profile['id']}/revisions/1")
    assert revision.status_code == 200, revision.text
    assert revision.json() == {
        "profile_id": profile["id"], "revision": 1, "name": "Workflow only",
        "values": _profile_values() | {"tool": "digital_silence"},
    }


def test_unknown_profile_reference_is_a_workflow_issue(profile_api):
    _, client, db_engine, _users = profile_api
    workflow_response = client.post("/api/v1/workflows", json={"name": "Unknown profile ref"})
    assert workflow_response.status_code == 201, workflow_response.text
    workflow = workflow_response.json()
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    profile = _create_profile(client, "Known profile")
    plan = [{"id": "check_1", "tool": "digital_silence",
             "profile": {"id": profile["id"], "revision": 1}}]
    preset = _create_analysis_preset(client, "Unknown reference preset", plan)
    saved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", headers=headers, json={
        "base_version": workflow["version"],
        "modules": [{
            "id": "analyse", "type_id": "analyse", "name": "Analyse",
            "position": {"x": 0, "y": 0},
            "settings": {
                "_preset": {"id": preset["id"], "revision": preset["revision"]},
                "plan": [{"id": "check_1", "tool": "digital_silence",
                          "profile": {"id": "pf-missing", "revision": 1}}],
            },
        }],
        "connections": [],
    })
    assert saved.status_code == 200, saved.text
    with db_engine.connect() as connection:
        assert workflow_issues(connection, workflow["id"]) == ["Unknown reference preset"]


def test_non_admin_cannot_add_unshared_profile_reference(profile_api):
    app, client, _, users = profile_api
    _as_user(app, users["owner"])
    owner_profile = _create_profile(client, "Owner profile")
    _as_user(app, users["recipient"])
    foreign_profile = _create_profile(client, "Foreign profile")

    _as_user(app, users["admin"])
    plan = [{"id": "check_1", "tool": "digital_silence",
             "profile": {"id": owner_profile["id"], "revision": 1}}]
    preset = _create_analysis_preset(client, "Analysis preset", plan)
    shared = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
        "shares": [{"user_id": users["owner"].id, "access": "use"}],
    })
    assert shared.status_code == 200, shared.text

    _as_user(app, users["owner"])
    workflow_response = client.post("/api/v1/workflows", json={"name": "Unavailable profile"})
    assert workflow_response.status_code == 201, workflow_response.text
    workflow = workflow_response.json()
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    saved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", headers=headers, json={
        "base_version": workflow["version"],
        "modules": [{
            "id": "analyse", "type_id": "analyse", "name": "Analyse",
            "position": {"x": 0, "y": 0},
            "settings": {
                "_preset": {"id": preset["id"], "revision": 1},
                "plan": [{
                    "id": "check_1", "tool": "digital_silence",
                    "profile": {"id": foreign_profile["id"], "revision": 1},
                }],
            },
        }],
        "connections": [],
    })
    assert (saved.status_code, saved.json()) == (422, {"detail": "Profil nicht verfügbar: Analysis preset"})
