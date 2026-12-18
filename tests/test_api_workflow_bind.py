"""Local-worker workflow binding API tests."""

from datetime import datetime, timezone
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import text

from api_worker_helpers import _job
from api_workflow_helpers import api_client
from auth_helpers import create_test_user, share_workflow
from marathon.modules import load_catalog
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.worker_fs_requests import store_fs_result
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.worker_auth import hash_token


@pytest.fixture
def bind_env(api_client, db_engine):
    """Provide workers and module descriptors for binding tests."""
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        connection.execute(text(
            "INSERT INTO workers (id, name, status, online, approved) VALUES "
            "('worker-a', 'Rechner A', 'ready', true, true), "
            "('worker-b', 'Rechner B', 'ready', true, true), "
            "('worker-pending', 'Wartet', 'ready', true, false)"
        ))
    return api_client, db_engine


def _module(module_id: str, type_id: str, key: str, value: object) -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": module_id,
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": {key: value},
        "locked": False,
    }


def _user(db_engine, email: str, role="user") -> AuthUser:
    with db_engine.begin() as connection:
        return create_test_user(connection, email, role)


def _workflow(db_engine, modules=None, *, owner_user_id=None, active=False, pausing=False, paused=False) -> str:
    modules = modules or [_module("watch", "watchfolder", "path", r"D:\Ingest")]
    with db_engine.begin() as connection:
        workflow_id = create_workflow(
            connection, f"Bind {uuid4().hex[:8]}", "", owner_user_id=owner_user_id
        )
        if active or pausing or paused:
            connection.execute(
                text("UPDATE workflows SET active = :active, pausing = :pausing, paused = :paused WHERE id = :id"),
                {"active": active, "pausing": pausing, "paused": paused, "id": workflow_id},
            )
        save_graph(connection, workflow_id, 1, modules, [])
    return workflow_id


def _worker_presence(db_engine, worker_id="worker-a") -> dict[str, str]:
    token = f"presence-{uuid4().hex}"
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
            "VALUES (:token_hash, :worker_id, 'presence', now() + interval '5 minutes')"
        ), {"token_hash": hash_token(token), "worker_id": worker_id})
    return {"X-Marathon-Worker-Presence": token}


def _bind(client, workflow_id: str, worker_id="worker-a", headers=None):
    return client.post(
        f"/api/v1/workflows/{workflow_id}/bind-local-worker",
        json={"worker_id": worker_id},
        headers=headers,
    )


def test_edit_access_and_unknown_workflow_are_checked_first(bind_env, db_engine):
    client, _ = bind_env
    unknown = _bind(client, "missing-workflow")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Workflow nicht gefunden"}

    viewer = _user(db_engine, "viewer@test.local")
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        share_workflow(connection, workflow_id, viewer.id, "view")
    client.app.dependency_overrides.clear()
    from marathon.server.api.deps import current_user
    client.app.dependency_overrides[current_user] = lambda: viewer
    denied = _bind(client, workflow_id)
    assert denied.status_code == 403
    assert denied.json() == {"detail": "Keine Berechtigung für diesen Workflow"}


def test_server_worker_is_rejected(bind_env):
    client, db_engine = bind_env
    response = _bind(client, _workflow(db_engine), "server-worker")
    assert response.status_code == 403
    assert response.json() == {"detail": "Kein Zugriff auf diesen Rechner"}


def test_unknown_worker_is_rejected(bind_env):
    client, db_engine = bind_env
    response = _bind(client, _workflow(db_engine), "missing-worker")
    assert response.status_code == 404
    assert response.json() == {"detail": "Rechner nicht gefunden"}


def test_non_admin_needs_matching_presence_proof(bind_env, db_engine):
    client, _ = bind_env
    workflow_id = _workflow(db_engine)
    user = _user(db_engine, "owner@test.local")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET owner_user_id = :user_id WHERE id = :id"),
                           {"user_id": user.id, "id": workflow_id})
    from marathon.server.api.deps import current_user
    client.app.dependency_overrides[current_user] = lambda: user
    response = _bind(client, workflow_id, headers=_worker_presence(db_engine, "worker-b"))
    assert response.status_code == 403
    assert response.json() == {"detail": "Kein Zugriff auf diesen Rechner"}


def test_unapproved_worker_is_rejected(bind_env):
    client, db_engine = bind_env
    response = _bind(client, _workflow(db_engine), "worker-pending")
    assert response.status_code == 403
    assert response.json() == {
        "detail": "Dieser Worker wartet auf Freigabe durch einen Administrator"
    }


@pytest.mark.parametrize("state", ["active", "pausing", "paused"])
def test_non_stopped_workflow_is_rejected(bind_env, state):
    client, db_engine = bind_env
    response = _bind(client, _workflow(db_engine, **{state: True}))
    assert response.status_code == 409
    assert response.json() == {"detail": "Workflow erst stoppen und laufende Jobs abwarten"}


@pytest.mark.parametrize("job_status", ["assigned", "running", "cancelling"])
def test_active_job_blocks_binding(bind_env, db_engine, job_status):
    client, _ = bind_env
    _job_id, workflow_id, _asset_id = _job(db_engine, worker_id=f"worker-{job_status}", status=job_status)
    response = _bind(client, workflow_id)
    assert response.status_code == 409
    assert response.json() == {"detail": "Workflow erst stoppen und laufende Jobs abwarten"}


def test_foreign_edit_lock_is_rejected(bind_env, db_engine):
    client, _ = bind_env
    workflow_id = _workflow(db_engine)
    holder = _user(db_engine, "lock-holder@test.local")
    from marathon.server.db.edit_locks import acquire_lock
    with db_engine.begin() as connection:
        acquire_lock(connection, holder, "workflow", workflow_id, None, 60)
    response = _bind(client, workflow_id)
    assert response.status_code == 409
    assert response.json() == {"detail": "Wird gerade bearbeitet von lock-holder@test.local"}


def test_workflow_without_local_paths_is_rejected(bind_env):
    client, db_engine = bind_env
    workflow_id = _workflow(db_engine, [_module("plain", "wait", "wait_s", 5)])
    response = _bind(client, workflow_id)
    assert response.status_code == 422
    assert response.json() == {"detail": "Workflow hat keine lokalen Pfade"}


def test_binding_saves_new_version_and_logs_intervention(bind_env, db_engine, monkeypatch):
    from marathon.server.api import local_fs

    client, _ = bind_env
    owner = _user(db_engine, "workflow-owner@test.local")
    workflow_id = _workflow(db_engine, [
        _module("watch", "watchfolder", "path", {
            "location": "local", "worker_id": None, "path": r"D:\Ingest",
        }),
        _module("copy", "copy", "target", {
            "location": "network", "worker_id": None, "path": r"\\nas\share",
        }),
    ], owner_user_id=owner.id)
    headers = _worker_presence(db_engine)
    async def fake_listing(*_args, **_kwargs):
        return "result", {}

    monkeypatch.setattr(local_fs, "await_worker_listing", fake_listing)
    response = _bind(client, workflow_id, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["graph"]["version"] == 3
    assert body["graph"] == client.get(f"/api/v1/workflows/{workflow_id}/graph").json()
    modules = {module["id"]: module for module in body["graph"]["modules"]}
    assert modules["watch"]["settings"]["path"] == {
        "location": "local", "worker_id": "worker-a", "path": r"D:\Ingest",
    }
    assert modules["copy"]["settings"]["target"] == {
        "location": "network", "worker_id": None, "path": r"\\nas\share",
    }
    assert body["checks"] == [{
        "module_id": "watch", "key": "path", "path": r"D:\Ingest",
        "status": "ok", "message": None,
    }]
    with db_engine.connect() as connection:
        event = connection.execute(text(
            "SELECT text FROM object_events WHERE object_type = 'workflow' AND object_id = :id"
        ), {"id": workflow_id}).scalar_one()
    assert event == "Auf Rechner Rechner A umgestellt"


def test_path_checks_share_results_and_timeout_deadline(bind_env, db_engine, monkeypatch):
    from marathon.server.api import local_fs, workflow_bind

    client, _ = bind_env
    workflow_id = _workflow(db_engine, [
        _module("a-good", "watchfolder", "path", r"D:\Good"),
        _module("b-missing", "watchfolder", "path", r"D:\Missing"),
        _module("c-same", "copy", "target", r"D:/Good/"),
        _module("d-silent", "move", "target", r"D:\Silent"),
        _module("e-invalid", "watchfolder", "path", "C:"),
    ])
    monkeypatch.setattr(workflow_bind, "path_test_timeout_s", 0.15)
    create_request = local_fs._create_request
    calls = []

    def fake_worker(engine, worker_id, path, include_files):
        request_id = create_request(engine, worker_id, path, include_files)
        calls.append((path, include_files))
        if path.casefold() == r"d:\good".casefold():
            result, error = {"path": path, "parent": "", "entries": [], "total_count": 0,
                             "truncated": False}, None
        elif path.casefold() == r"d:\missing".casefold():
            result, error = None, "not_found"
        else:
            return request_id
        with db_engine.begin() as connection:
            store_fs_result(connection, request_id, worker_id, datetime.now(timezone.utc), result, error)
        return request_id

    monkeypatch.setattr(local_fs, "_create_request", fake_worker)
    started = monotonic()
    response = _bind(client, workflow_id)
    assert monotonic() - started < 1
    assert response.status_code == 200, response.text
    checks = response.json()["checks"]
    by_module = {check["module_id"]: check for check in checks}
    assert by_module["a-good"]["status"] == "ok"
    assert by_module["a-good"]["message"] is None
    assert by_module["b-missing"]["status"] == "missing"
    assert by_module["b-missing"]["message"] == "Ordner nicht gefunden: D:\\Missing"
    assert by_module["c-same"]["status"] == "ok"
    assert by_module["c-same"]["path"] == r"D:\Good"
    assert by_module["d-silent"]["status"] == "error"
    assert by_module["d-silent"]["message"] == "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"
    assert by_module["e-invalid"]["status"] == "error"
    assert by_module["e-invalid"]["message"] == "Nur Laufwerke dieses Rechners, z. B. D:\\Ingest"
    assert calls == [(r"D:\Good", False), (r"D:\Missing", False), (r"D:\Silent", False)]


def test_binding_reassigns_local_rendition_paths_and_labels_missing_folder(bind_env, db_engine, monkeypatch):
    from marathon.modules import transcode
    from marathon.server.api import local_fs

    monkeypatch.setitem(transcode.MODULE, "settings", [{
        "key": "renditions", "label": "Ausgänge", "type": "rows", "default": [],
        "columns": [{"key": "target", "label": "Ordner", "type": "path"}],
    }])
    client, _ = bind_env
    rows = [
        {"id": "r_one", "name": "First", "target": {
            "location": "local", "worker_id": "worker-b", "path": r"D:\Good",
        }},
        {"id": "r_two", "name": "Second", "target": {
            "location": "local", "worker_id": "worker-b", "path": r"D:\Missing",
        }},
        {"id": "r_three", "name": "Third", "target": {
            "location": "network", "worker_id": None, "path": r"\\nas\share",
        }},
    ]
    workflow_id = _workflow(db_engine, [_module("encode", "transcode", "renditions", rows)])
    calls = []

    async def fake_listing(_request, _engine, worker_id, path, _include_files, _deadline):
        calls.append((worker_id, path))
        return ("result", {}) if path == r"D:\Good" else ("error", "not_found")

    monkeypatch.setattr(local_fs, "await_worker_listing", fake_listing)
    response = _bind(client, workflow_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["graph"] == client.get(f"/api/v1/workflows/{workflow_id}/graph").json()
    assert body["graph"]["modules"][0]["settings"] == {"renditions": [
        {**row, "target": {**row["target"], "worker_id": "worker-a"}} for row in rows[:2]
    ] + rows[2:]}
    assert calls == [("worker-a", r"D:\Good"), ("worker-a", r"D:\Missing")]
    assert body["checks"] == [
        {"module_id": "encode", "key": "renditions[0].target", "path": r"D:\Good",
         "status": "ok", "message": None},
        {"module_id": "encode", "key": "renditions[1].target", "path": r"D:\Missing",
         "status": "missing", "message": r"Ausgänge 2: Ordner – Ordner nicht gefunden: D:\Missing"},
    ]


@pytest.mark.parametrize("stop", ["deadline", "disconnect"])
def test_binding_stops_while_listing_request_creation_is_blocked(bind_env, monkeypatch, stop):
    from starlette.requests import Request

    from marathon.server.api import local_fs, workflow_bind

    client, db_engine = bind_env
    workflow_id = _workflow(db_engine, [
        _module("watch", "watchfolder", "path", r"D:\Ingest"),
        _module("copy", "copy", "target", r"D:\Other"),
    ])
    deadline = 0.25 if stop == "deadline" else 10.0
    monkeypatch.setattr(workflow_bind, "path_test_timeout_s", deadline)
    entered, release, disconnected, deleted = Event(), Event(), Event(), Event()
    created_paths, read_ids, deleted_ids, responses = [], [], [], []

    def create(_engine, _worker_id, path, _include_files):
        created_paths.append(path)
        entered.set()
        release.wait()
        return "late-request"

    def read(_engine, request_id):
        read_ids.append(request_id)
        return {"result": {}, "error": None}

    def delete(_engine, request_id):
        deleted_ids.append(request_id)
        deleted.set()

    async def is_disconnected(_request):
        return disconnected.is_set()

    monkeypatch.setattr(local_fs, "_create_request", create)
    monkeypatch.setattr(local_fs, "_read_request", read)
    monkeypatch.setattr(local_fs, "_delete_request", delete)
    monkeypatch.setattr(Request, "is_disconnected", is_disconnected)
    caller = Thread(target=lambda: responses.append(_bind(client, workflow_id)), daemon=True)
    started = monotonic()
    caller.start()
    try:
        assert entered.wait(1)
        if stop == "disconnect":
            disconnected.set()
        limit = deadline + 1 if stop == "deadline" else 1
        caller.join(timeout=max(0, started + limit - monotonic()))
        assert not caller.is_alive(), "Binding waited for the blocked request creation"
        assert responses[0].status_code == 200, responses[0].text
        checks = responses[0].json()["checks"]
        assert [(check["status"], check["message"]) for check in checks] == [
            ("error", "Dieser Rechner antwortet nicht – läuft der Marathon-Client?")
        ] * 2
    finally:
        release.set()
        caller.join(timeout=1)

    assert deleted.wait(1)
    assert deleted_ids == ["late-request"]
    assert len(created_paths) == 1
    assert read_ids == []
