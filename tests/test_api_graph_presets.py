"""Preset enforcement and revision metadata in workflow graphs."""

# IMPORTS
import pytest
from sqlalchemy import text
from fastapi.testclient import TestClient

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.server.app import create_app


# FIXTURES
@pytest.fixture
def preset_api(db_engine):
    """Provide a synchronized module catalog and an admin graph API client."""
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "owner", "guest", email_domain="graph-preset.local")
    admin, owner, guest = (users[name] for name in ("admin", "owner", "guest"))
    app = create_app(engine=db_engine, sync_catalog=True)
    sign_in(app, admin)
    with TestClient(app) as client:
        yield app, client, db_engine, admin, owner, guest


# FUNC
def _create_workflow(client, name: str) -> tuple[dict, dict[str, str]]:
    response = client.post("/api/v1/workflows", json={"name": name})
    assert response.status_code == 201, response.text
    workflow = response.json()
    return workflow, edit_lock_headers(client, "workflow", workflow["id"])


def _module_settings(preset: dict | None = None, **settings) -> dict:
    return {**settings, **({"_preset": preset} if preset is not None else {})}


def _graph_body(workflow: dict, settings: dict, include_plain_module: bool = False) -> dict:
    modules = [{
        "id": "watch",
        "type_id": "watchfolder",
        "name": "Ordner",
        "position": {"x": 1, "y": 2},
        "settings": settings,
    }]
    if include_plain_module:
        modules.append({
            "id": "plain",
            "type_id": "watchfolder",
            "name": "Ohne Preset",
            "position": {"x": 3, "y": 4},
            "settings": {"path": "\\\\server\\share"},
        })
    return {"base_version": workflow["version"], "modules": modules, "connections": []}


def _create_watch_preset(client, name: str = "Watch preset") -> dict:
    response = client.post("/api/v1/presets", json={
        "name": name,
        "module_type_id": "watchfolder",
        "settings": {
            "path": "\\\\server\\share",
            "include": ".mov",
            "exclude": ".tmp",
            "wait_s": 30,
            "recursive": False,
        },
        "locked_keys": ["wait_s"],
    })
    assert response.status_code == 201, response.text
    return response.json()


# TESTS
def test_graph_enforces_original_preset_revision_and_duplicates_settings(preset_api):
    _, client, _, _, _, _ = preset_api
    preset = _create_watch_preset(client)
    workflow, headers = _create_workflow(client, "Preset enforcement")
    initial_settings = _module_settings(
        {"id": preset["id"], "revision": 1},
        path="\\\\server\\share",
        include=".avi",
        exclude=".tmp",
        wait_s=0,
        recursive=False,
    )
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, initial_settings, include_plain_module=True),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    modules = {module["id"]: module for module in saved.json()["modules"]}
    assert modules["watch"]["settings"]["wait_s"] == 30
    assert modules["watch"]["settings"]["include"] == ".avi"
    assert modules["plain"]["preset"] is None

    updated = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": "Watch preset revision 2",
        "description": "",
        "settings": {
            "path": "\\\\server\\share",
            "include": ".mov",
            "exclude": ".tmp",
            "wait_s": 90,
            "recursive": True,
        },
        "locked_keys": ["recursive"],
        "hidden_keys": [],
    })
    assert updated.status_code == 200, updated.text
    graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert graph.status_code == 200, graph.text
    current_modules = {module["id"]: module for module in graph.json()["modules"]}
    assert current_modules["watch"]["preset"] == {
        "id": preset["id"],
        "name": "Watch preset revision 2",
        "revision": 1,
        "current_revision": 2,
        "locked_keys": ["wait_s"],
        "hidden_keys": [],
        "is_standard": False,
        "deleted": False,
    }

    workflow["version"] = graph.json()["version"]
    changed_settings = _module_settings(
        {"id": preset["id"], "revision": 1},
        path="\\\\server\\share",
        include=".mkv",
        exclude=".tmp",
        wait_s=0,
        recursive=True,
    )
    saved_again = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, changed_settings, include_plain_module=True),
        headers=headers,
    )
    assert saved_again.status_code == 200, saved_again.text
    saved_modules = {module["id"]: module for module in saved_again.json()["modules"]}
    assert saved_modules["watch"]["settings"]["wait_s"] == 30
    assert saved_modules["watch"]["settings"]["include"] == ".mkv"
    assert saved_modules["watch"]["preset"]["revision"] == 1
    assert saved_modules["watch"]["preset"]["current_revision"] == 2

    duplicate = client.post(f"/api/v1/workflows/{workflow['id']}/duplicate")
    assert duplicate.status_code == 201, duplicate.text
    duplicate_graph = client.get(f"/api/v1/workflows/{duplicate.json()['id']}/graph")
    assert duplicate_graph.status_code == 200, duplicate_graph.text
    copied = {module["id"]: module for module in duplicate_graph.json()["modules"]}
    assert copied["watch"]["settings"]["_preset"] == {"id": preset["id"], "revision": 1}


@pytest.mark.parametrize("role", ["admin", "guest"])
@pytest.mark.parametrize("reference", [
    None,
    {},
    {"revision": 1},
    {"id": 7, "revision": 1},
    {"id": "ps-valid", "revision": True},
    {"id": "ps-valid", "revision": 1, "extra": True},
])
def test_graph_rejects_invalid_preset_reference(preset_api, reference, role):
    app, client, _, _, _, guest = preset_api
    if role == "guest":
        sign_in(app, guest)
    workflow, headers = _create_workflow(client, "Ungültiges Preset")
    settings = {"_preset": reference, "path": "\\\\server\\share"}
    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, settings),
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Preset-Angabe ungültig: Ordner"}


@pytest.mark.parametrize("case", ["wrong_module", "missing_revision"])
@pytest.mark.parametrize("role", ["admin", "guest"])
def test_graph_reports_missing_mismatched_or_missing_revision_preset(preset_api, case, role):
    app, client, _, _, _, guest = preset_api
    if case == "wrong_module":
        response = client.post("/api/v1/presets", json={
            "name": "Wait preset",
            "module_type_id": "wait",
            "settings": {"wait_s": 30},
        })
        assert response.status_code == 201, response.text
        reference = {"id": response.json()["id"], "revision": 1}
    elif case == "missing_revision":
        preset = _create_watch_preset(client)
        reference = {"id": preset["id"], "revision": 99}
    if role == "guest":
        sign_in(app, guest)

    workflow, headers = _create_workflow(client, f"Preset-Fehler {case}")
    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, _module_settings(reference, path="\\\\server\\share")),
        headers=headers,
    )
    expected = {
        "wrong_module": "Preset passt nicht zum Baustein: Ordner",
        "missing_revision": "Preset-Stand nicht gefunden: Ordner",
    }[case]
    assert response.status_code == 422
    assert response.json() == {"detail": expected}


def test_graph_reports_missing_integer_preset_revision(preset_api):
    _, client, _, _, _, _ = preset_api
    preset = _create_watch_preset(client)
    workflow, headers = _create_workflow(client, "Fehlender Preset-Stand 0")

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, _module_settings(
            {"id": preset["id"], "revision": 0}, path="\\\\server\\share",
        )),
        headers=headers,
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Preset-Stand nicht gefunden: Ordner"}


@pytest.mark.parametrize("role", ["admin", "guest"])
def test_missing_preset_reference_is_removed_without_changing_values(preset_api, role):
    app, client, _engine, admin, _owner, guest = preset_api
    if role == "guest":
        sign_in(app, guest)
    workflow, headers = _create_workflow(client, f"Fehlendes Preset {role}")
    settings = _module_settings(
        {"id": "ps-missing", "revision": 1},
        path="\\\\server\\share",
        wait_s=17,
    )

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, settings),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    module = response.json()["modules"][0]
    assert module["preset"] is None
    assert "_preset" not in module["settings"]
    assert module["settings"]["wait_s"] == 17


def test_deleted_preset_is_removed_while_workflow_values_remain(preset_api):
    app, client, _engine, admin, _owner, guest = preset_api
    preset = _create_watch_preset(client)
    workflow, headers = _create_workflow(client, "Gelöschtes Preset")
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, _module_settings(
            {"id": preset["id"], "revision": 1},
            path="\\\\server\\share",
            wait_s=7,
        )),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    deleted = client.delete(f"/api/v1/presets/{preset['id']}")
    assert deleted.status_code == 204, deleted.text
    shared = client.put(f"/api/v1/access/workflow/{workflow['id']}/shares", json={
        "shares": [{"user_id": guest.id, "access": "view"}],
    })
    assert shared.status_code == 200, shared.text
    sign_in(app, guest)
    trashed_graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert trashed_graph.status_code == 200, trashed_graph.text
    assert trashed_graph.json()["modules"][0]["preset"]["deleted"] is True
    deleted_revision = client.get(f"/api/v1/presets/{preset['id']}/revisions/1")
    assert deleted_revision.status_code == 404
    assert deleted_revision.json() == {"detail": "Preset nicht gefunden"}
    sign_in(app, admin)
    saved_graph = saved.json()
    followup = _graph_body(saved_graph, _module_settings(
        {"id": preset["id"], "revision": 1},
        path="\\\\server\\share",
        wait_s=7,
    ))

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph", json=followup, headers=headers,
    )

    assert response.status_code == 200, response.text
    module = response.json()["modules"][0]
    assert "_preset" not in module["settings"]
    assert module["settings"]["wait_s"] == 7
    assert module["preset"] is None


def test_non_admin_requires_visible_preset(preset_api):
    app, client, _engine, _admin, _owner, guest = preset_api
    preset = _create_watch_preset(client, "Privates Preset")
    sign_in(app, guest)
    workflow, headers = _create_workflow(client, "Nicht sichtbares Preset")

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, _module_settings(
            {"id": preset["id"], "revision": 1}, path="\\\\server\\share",
        )),
        headers=headers,
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Preset nicht verfügbar: Ordner"}


def test_non_admin_may_keep_unchanged_unpreset_module_but_not_edit_it(preset_api):
    app, client, _engine, admin, _owner, guest = preset_api
    workflow, headers = _create_workflow(client, "Unverändertes Modul")
    initial = _graph_body(workflow, {"path": "\\\\server\\share", "_layout": {"x": 1}})
    saved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json=initial, headers=headers)
    assert saved.status_code == 200, saved.text
    shared = client.put(
        f"/api/v1/access/workflow/{workflow['id']}/shares",
        json={"shares": [{"user_id": guest.id, "access": "edit"}]},
    )
    assert shared.status_code == 200, shared.text
    unlocked = client.delete(f"/api/v1/access/workflow/{workflow['id']}/lock", headers=headers)
    assert unlocked.status_code == 204, unlocked.text
    sign_in(app, guest)
    user_headers = edit_lock_headers(client, "workflow", workflow["id"])
    unchanged = _graph_body(saved.json(), {"path": "\\\\server\\share", "_layout": {"x": 9}})

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph", json=unchanged, headers=user_headers,
    )

    assert response.status_code == 200, response.text
    next_graph = response.json()
    changed = _graph_body(next_graph, {"path": "\\\\other\\share", "_layout": {"x": 9}})
    rejected = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph", json=changed, headers=user_headers,
    )
    assert rejected.status_code == 422
    assert rejected.json() == {"detail": "Modul ohne Preset: Ordner"}


@pytest.mark.parametrize("role", ["admin", "guest"])
def test_graph_overrides_locked_and_hidden_values_for_every_user(preset_api, role):
    app, client, _engine, admin, _owner, guest = preset_api
    preset = _create_watch_preset(client, f"Gesperrt und verborgen {role}")
    updated = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": preset["name"],
        "description": "",
        "settings": {
            "path": "\\\\server\\share",
            "include": ".mov",
            "exclude": ".tmp",
            "wait_s": 30,
            "recursive": False,
        },
        "locked_keys": ["wait_s"],
        "hidden_keys": ["recursive"],
    })
    assert updated.status_code == 200, updated.text
    if role == "guest":
        share = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
            "shares": [{"user_id": guest.id, "access": "use"}],
        })
        assert share.status_code == 200, share.text
        sign_in(app, guest)
    workflow, headers = _create_workflow(client, f"Gesperrt und verborgen {role}")
    supplied = _module_settings(
        {"id": preset["id"], "revision": 2},
        path="\\\\server\\share",
        include=".avi",
        exclude=".tmp",
        wait_s=0,
        recursive=True,
    )

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, supplied),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    module = response.json()["modules"][0]
    assert module["settings"]["wait_s"] == 30
    assert module["settings"]["recursive"] is False
    assert module["preset"] == {
        "id": preset["id"],
        "name": preset["name"],
        "revision": 2,
        "current_revision": 2,
        "locked_keys": ["wait_s"],
        "hidden_keys": ["recursive"],
        "is_standard": False,
        "deleted": False,
    }


def test_release_a_preset_owner_may_use_but_not_manage_it(preset_api):
    app, client, db_engine, _admin, _owner, guest = preset_api
    preset = _create_watch_preset(client, "Release-A-Besitzer")
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE presets SET owner_user_id = :owner_id WHERE id = :preset_id"
            ),
            {"owner_id": guest.id, "preset_id": preset["id"]},
        )

    sign_in(app, guest)
    workflow, headers = _create_workflow(client, "Release-A-Preset verwenden")
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, _module_settings(
            {"id": preset["id"], "revision": 1}, path="\\\\server\\share",
        )),
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["modules"][0]["preset"]["id"] == preset["id"]

    changed = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": preset["name"],
        "description": "",
        "settings": preset["settings"],
        "locked_keys": preset["locked_keys"],
        "hidden_keys": preset["hidden_keys"],
    })
    assert changed.status_code == 403
    assert changed.json() == {"detail": "Nur für Admins"}

