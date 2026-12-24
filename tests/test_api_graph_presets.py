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
    assert rejected.json() == {"detail": "Modul ohne Preset: Watchfolder"}


def test_non_admin_may_move_only_preset_original_block_layout(preset_api):
    app, client, _engine, _admin, _owner, guest = preset_api
    profile_response = client.post("/api/v1/profiles", json={
        "module_type_id": "transcode", "kind": "transcode", "name": "Layout profile",
        "values": {
            "container": "MP4", "metadata": False,
            "video": {"enabled": True, "codec": "H.264", "frame": "Fest", "width": 1920, "height": 1080,
                      "rate_control": "Variable Bitrate", "bit_depth": "8 Bit", "color": "BT.709",
                      "scan": "Progressiv", "fit": "Mit Balken auffüllen", "fallback_fps": "25", "bitrate": "10",
                      "maxrate": "10,5", "bufsize": "20", "cpu_preset": "medium",
                      "nvenc_preset": "p5"},
            "timecode": {"mode": "Wie Quelle"},
            "audio": {"enabled": True, "codec": "AAC", "bitrate": "320", "sample_rate": "48000",
                      "layout": "Stereo", "tracks": 1, "mix": "Erste Kanäle"},
        },
    })
    assert profile_response.status_code == 201, profile_response.text
    profile_id = profile_response.json()["id"]
    preset_response = client.post("/api/v1/presets", json={
        "name": "Transcode layout",
        "module_type_id": "transcode",
        "settings": {
            "renditions": [{"id": "r_proxy", "name": "Proxy", "profile": {"id": profile_id, "revision": 1}, "target": "\\\\server\\share", "name_pattern": "{name}_{ausgang}"}],
            "encoder": "Automatisch",
        },
        "locked_keys": [],
    })
    assert preset_response.status_code == 201, preset_response.text
    preset = preset_response.json()
    preset_share = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
        "shares": [{"user_id": guest.id, "access": "use"}],
    })
    assert preset_share.status_code == 200, preset_share.text
    profile_share = client.put(f"/api/v1/access/profile/{profile_id}/shares", json={
        "shares": [{"user_id": guest.id, "access": "use"}],
    })
    assert profile_share.status_code == 200, profile_share.text

    workflow, admin_headers = _create_workflow(client, "Original-Layout mit Preset")
    original_layout = {"original": {"x": 300, "y": -40}}
    module_settings = {
        **preset["settings"],
        "_preset": {"id": preset["id"], "revision": preset["revision"]},
        "_layout": original_layout,
    }
    initial = {
        "base_version": workflow["version"],
        "modules": [{
            "id": "transcode",
            "type_id": "transcode",
            "name": "Transcode",
            "position": {"x": 100, "y": 200},
            "settings": module_settings,
        }],
        "connections": [],
    }
    saved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json=initial, headers=admin_headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["modules"][0]["settings"]["_layout"] == original_layout

    workflow_share = client.put(f"/api/v1/access/workflow/{workflow['id']}/shares", json={
        "shares": [{"user_id": guest.id, "access": "edit"}],
    })
    assert workflow_share.status_code == 200, workflow_share.text
    unlocked = client.delete(f"/api/v1/access/workflow/{workflow['id']}/lock", headers=admin_headers)
    assert unlocked.status_code == 204, unlocked.text
    sign_in(app, guest)
    user_headers = edit_lock_headers(client, "workflow", workflow["id"])
    current = client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert current.status_code == 200, current.text
    graph = current.json()
    module = graph["modules"][0]
    moved_layout = {"original": {"x": 410, "y": -20}}
    moved = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json={
        "base_version": graph["version"],
        "modules": [{
            "id": module["id"],
            "type_id": module["type_id"],
            "name": module["name"],
            "position": module["position"],
            "settings": {**module["settings"], "_layout": moved_layout},
        }],
        "connections": graph["connections"],
    }, headers=user_headers)

    assert moved.status_code == 200, moved.text
    moved_module = moved.json()["modules"][0]
    assert moved_module["position"] == module["position"]
    assert moved_module["settings"]["_layout"] == moved_layout


@pytest.mark.parametrize("role", ["admin", "guest"])
@pytest.mark.parametrize("case", ["overridden", "omitted"])
def test_graph_restores_locked_and_hidden_values_for_every_user(preset_api, role, case):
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
        **({"wait_s": 0, "recursive": True} if case == "overridden" else {}),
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


def test_preset_owner_may_use_and_manage_it(preset_api):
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
    assert changed.status_code == 200, changed.text
    assert changed.json()["revision"] == 2


def test_non_admin_may_add_module_without_settings_without_preset(preset_api):
    app, client, _engine, _admin, _owner, guest = preset_api
    workflow, admin_headers = _create_workflow(client, "Baustein ohne Einstellungen")
    shared = client.put(
        f"/api/v1/access/workflow/{workflow['id']}/shares",
        json={"shares": [{"user_id": guest.id, "access": "edit"}]},
    )
    assert shared.status_code == 200, shared.text
    unlocked = client.delete(f"/api/v1/access/workflow/{workflow['id']}/lock", headers=admin_headers)
    assert unlocked.status_code == 204, unlocked.text
    sign_in(app, guest)
    user_headers = edit_lock_headers(client, "workflow", workflow["id"])

    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={
            "base_version": workflow["version"],
            "modules": [{
                "id": "collect",
                "type_id": "collect",
                "name": "Sammelpunkt",
                "position": {"x": 1, "y": 2},
                "settings": {},
            }],
            "connections": [],
        },
        headers=user_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["modules"][0]["settings"] == {}



def test_graph_uses_preset_name_and_description_and_tracks_renames(preset_api):
    _, client, db_engine, _, _, _ = preset_api
    preset = client.post("/api/v1/presets", json={
        "name": "Original module name", "description": "Original module description",
        "module_type_id": "watchfolder",
        "settings": {
            "path": "\\\\server\\share", "include": ".mov", "exclude": ".tmp",
            "wait_s": 30, "recursive": False,
        },
    }).json()
    workflow, headers = _create_workflow(client, "Preset module metadata")
    settings = _module_settings(
        {"id": preset["id"], "revision": 1}, path="\\\\server\\share",
        include=".mov", exclude=".tmp", wait_s=30, recursive=False,
    )
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, settings, include_plain_module=True), headers=headers,
    )
    assert saved.status_code == 200, saved.text
    modules = {module["id"]: module for module in saved.json()["modules"]}
    assert modules["watch"]["name"] == "Original module name"
    assert modules["watch"]["description"] == "Original module description"
    with db_engine.connect() as connection:
        module_type = connection.execute(
            text("SELECT name, description FROM module_types WHERE id = 'watchfolder'")
        ).mappings().one()
    assert modules["plain"]["name"] == module_type["name"]
    assert modules["plain"]["description"] == module_type["description"]
    saved_version = saved.json()["version"]

    renamed = client.put(f"/api/v1/presets/{preset['id']}", json={
        "name": "Renamed module", "description": "Updated module description",
        "settings": preset["settings"], "locked_keys": [], "hidden_keys": [],
    })
    assert renamed.status_code == 200, renamed.text
    graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert graph.status_code == 200, graph.text
    modules = {module["id"]: module for module in graph.json()["modules"]}
    assert modules["watch"]["name"] == "Renamed module"
    assert modules["watch"]["description"] == "Updated module description"
    assert graph.json()["version"] == saved_version


def test_graph_rejects_changing_a_locked_preset_selection(preset_api):
    _, client, _, _, _, _ = preset_api
    original = _create_watch_preset(client, "Locked selection")
    locked = client.put(f"/api/v1/presets/{original['id']}", json={
        "name": original["name"], "description": "", "settings": original["settings"],
        "locked_keys": ["_preset"], "hidden_keys": [],
    })
    assert locked.status_code == 200, locked.text
    replacement = _create_watch_preset(client, "Replacement selection")
    workflow, headers = _create_workflow(client, "Locked preset selection")

    initial = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(workflow, _module_settings(
            {"id": original["id"], "revision": locked.json()["revision"]},
            path="\\\\server\\share", include=".mov", exclude=".tmp",
            wait_s=30, recursive=False,
        )),
        headers=headers,
    )
    assert initial.status_code == 200, initial.text
    current = initial.json()
    changed = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=_graph_body(current, _module_settings(
            {"id": replacement["id"], "revision": replacement["revision"]},
            path="\\\\server\\share", include=".mov", exclude=".tmp",
            wait_s=30, recursive=False,
        )),
        headers=headers,
    )
    assert (changed.status_code, changed.json()) == (
        422, {"detail": "Preset ist gesperrt: Locked selection"},
    )


@pytest.mark.parametrize("role", ["admin", "guest"])
def test_graph_rejects_changing_a_hidden_preset_selection(preset_api, role):
    app, client, engine, _, _, guest = preset_api
    original = _create_watch_preset(client, "Hidden selection")
    replacement = _create_watch_preset(client, "Other selection")
    newer = client.put(f"/api/v1/presets/{original['id']}", json={
        "name": original["name"], "description": "", "settings": original["settings"],
        "locked_keys": [], "hidden_keys": [],
    })
    assert newer.status_code == 200, newer.text
    # Exercise the graph guard independently of preset write validation.
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE preset_revisions SET hidden_keys = '[\"_preset\"]'::jsonb "
            "WHERE preset_id = :id AND revision = :revision"
        ), {"id": original["id"], "revision": original["revision"]})
    if role == "guest":
        for preset in (original, replacement):
            shared = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
                "shares": [{"user_id": guest.id, "access": "use"}],
            })
            assert shared.status_code == 200, shared.text
        sign_in(app, guest)

    workflow, headers = _create_workflow(client, "Hidden preset selection")
    path = f"/api/v1/workflows/{workflow['id']}/graph"

    def save(current, preset):
        reference = {"id": preset["id"], "revision": preset["revision"]}
        return client.put(path, json=_graph_body(current, _module_settings(reference, **original["settings"])), headers=headers)

    initial = save(workflow, original)
    assert initial.status_code == 200, initial.text
    changed = save(initial.json(), replacement)
    assert (changed.status_code, changed.json().get("detail")) == (
        422, "Preset ist gesperrt: Hidden selection",
    )
    advanced = save(initial.json(), newer.json())
    assert advanced.status_code == 200, advanced.text
    assert advanced.json()["modules"][0]["settings"]["_preset"] == {
        "id": original["id"], "revision": newer.json()["revision"],
    }
