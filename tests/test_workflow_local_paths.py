"""Workflow validation for local paths assigned to a single worker."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import edit_lock_headers, sign_in
from marathon.common.path_ref import PathRef
from marathon.modules import load_catalog, module_path_refs
from marathon.server.app import create_app
from marathon.server.db.catalog_writes import sync_module_types


LOCAL_A = {"location": "local", "worker_id": "wrk_a", "path": "C:\\watch"}
LOCAL_B = {"location": "local", "worker_id": "wrk_b", "path": "D:\\target"}
NETWORK = "\\\\server\\share"


# FIXTURES
@pytest.fixture
def api_client(db_engine, tmp_path):
    """Provide a client with the current module catalog installed."""
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO users (id, email, display_name, role) "
            "VALUES ('test-admin', 'admin@test.local', 'Test Admin', 'admin')"
        ))
        sync_module_types(connection, load_catalog())
    app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(app)
    with TestClient(app) as client:
        yield client


# FUNC
def _module(module_id, type_id, name, settings):
    return {
        "id": module_id,
        "type_id": type_id,
        "name": name,
        "position": {"x": 0, "y": 0},
        "settings": settings,
    }


def _save_graph(client, workflow, headers, modules):
    return client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={"base_version": 1, "modules": modules, "connections": []},
        headers=headers,
    )


def _workflow_with_lock(client, name):
    workflow = client.post("/api/v1/workflows", json={"name": name}).json()
    headers = edit_lock_headers(client, "workflow", workflow["id"])
    return workflow, headers


# TESTS
def test_module_path_refs_reads_watchfolder_and_copy_paths():
    assert module_path_refs("watchfolder", {"path": LOCAL_A}) == [
        ("path", PathRef("local", "wrk_a", "C:\\watch")),
    ]
    assert module_path_refs("watchfolder", {"path": "C:\\watch"}) == [
        ("path", PathRef("local", None, "C:\\watch")),
    ]
    assert module_path_refs("copy_file", {"target": LOCAL_B}) == [
        ("target", PathRef("local", "wrk_b", "D:\\target")),
    ]
    assert module_path_refs("unknown", {}) == []


def test_graph_with_local_paths_on_different_workers_is_rejected(api_client, db_engine):
    workflow, headers = _workflow_with_lock(api_client, "Rechnerkonflikt")
    response = _save_graph(api_client, workflow, headers, [
        _module("watch", "watchfolder", "Watch", {"path": LOCAL_A}),
        _module("copy", "copy_file", "Copy", {"target": LOCAL_B}),
    ])

    assert response.status_code == 422
    assert response.json()["detail"] == "Alle lokalen Pfade eines Workflows müssen auf demselben Rechner liegen"
    with db_engine.connect() as connection:
        version = connection.execute(
            text("SELECT current_version FROM workflows WHERE id = :id"), {"id": workflow["id"]}
        ).scalar_one()
        version_count = connection.execute(
            text("SELECT COUNT(*) FROM workflow_versions WHERE workflow_id = :id"),
            {"id": workflow["id"]},
        ).scalar_one()
    assert (version, version_count) == (1, 1)


def test_graph_with_same_worker_and_network_paths_is_saved(api_client):
    workflow, headers = _workflow_with_lock(api_client, "Gleicher Rechner")
    response = _save_graph(api_client, workflow, headers, [
        _module("watch", "watchfolder", "Watch", {"path": LOCAL_A}),
        _module("copy", "copy_file", "Copy", {"target": {**LOCAL_A, "path": "D:\\target"}}),
        _module("network", "copy_file", "Network", {"target": NETWORK}),
    ])

    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2


def test_start_local_path_without_worker_is_not_startable(api_client):
    workflow, headers = _workflow_with_lock(api_client, "Rechner fehlt")
    saved = _save_graph(api_client, workflow, headers, [
        _module("watch", "watchfolder", "Watch", {"path": "C:\\watch"}),
    ])
    assert saved.status_code == 200, saved.text

    response = api_client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": True})

    assert response.status_code == 409
    assert "Watch" in response.json()["detail"]


def test_start_and_duplicate_reject_persisted_worker_conflict(api_client, db_engine):
    workflow, headers = _workflow_with_lock(api_client, "Gespeicherter Konflikt")
    saved = _save_graph(api_client, workflow, headers, [
        _module("watch", "watchfolder", "Watch", {"path": LOCAL_A}),
        _module("copy", "copy_file", "Copy", {"target": {**LOCAL_A, "path": "D:\\target"}}),
    ])
    assert saved.status_code == 200, saved.text
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE workflow_modules SET settings = "
                "jsonb_set(settings, '{target,worker_id}', CAST(:worker_id AS jsonb)) "
                "WHERE workflow_id = :id AND version = 2 AND id = 'copy'"
            ),
            {"id": workflow["id"], "worker_id": '"wrk_b"'},
        )

    started = api_client.put(f"/api/v1/workflows/{workflow['id']}/active", json={"active": True})
    assert started.status_code == 409
    assert started.json()["detail"] == (
        "Workflow kann nicht gestartet werden. Einstellungen prüfen: Copy, Watch"
    )

    duplicate = api_client.post(f"/api/v1/workflows/{workflow['id']}/duplicate")
    assert duplicate.status_code == 422
    assert duplicate.json()["detail"] == "Alle lokalen Pfade eines Workflows müssen auf demselben Rechner liegen"
    with db_engine.connect() as connection:
        workflow_count = connection.execute(text("SELECT COUNT(*) FROM workflows")).scalar_one()
    assert workflow_count == 1
