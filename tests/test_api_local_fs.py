"""Local worker filesystem listing API tests."""

import asyncio
from datetime import datetime, timezone
from threading import Event, Thread
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.worker_fs_requests import store_fs_result
from marathon.server.worker_auth import hash_token


@pytest.fixture
def local_fs_client(db_engine, tmp_path):
    """Create an authenticated API client with approved and pending workers."""
    with db_engine.begin() as connection:
        for worker_id, approved in (("worker-a", True), ("worker-b", True), ("worker-pending", False)):
            connection.execute(
                text(
                    "INSERT INTO workers (id, name, status, online, approved) "
                    "VALUES (:id, :name, 'ready', true, :approved)"
                ),
                {"id": worker_id, "name": worker_id, "approved": approved},
            )
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=static_dir, engine=db_engine, worker_token="server-token-local-fs-test")
    sign_in(app)
    with TestClient(app, base_url="https://testserver") as client:
        yield client


def _request(client, worker_id="worker-a", path="", headers=None, **params):
    query = {"worker_id": worker_id, "path": path, **params}
    return client.get("/api/v1/local-worker/entries", params=query, headers=headers)


def _wait_for_no_requests(db_engine, timeout=5):
    """Wait for best-effort background cleanup to finish."""
    deadline = monotonic() + timeout
    while True:
        with db_engine.connect() as connection:
            if connection.execute(text("SELECT count(*) FROM worker_fs_requests")).scalar_one() == 0:
                return
        if monotonic() >= deadline:
            raise AssertionError("Filesystem request cleanup did not finish")
        sleep(0.02)


def _presence(client, db_engine, worker_id="worker-a"):
    token = f"presence-{worker_id}"
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
                "VALUES (:token_hash, :worker_id, 'presence', now() + interval '5 minutes')"
            ),
            {"token_hash": hash_token(token), "worker_id": worker_id},
        )
    return {"X-Marathon-Worker-Presence": token}


def test_foreign_worker_requires_matching_presence_proof(local_fs_client, db_engine):
    local_fs_client.app.dependency_overrides[current_user] = lambda: AuthUser(
        "test-user", "user@test.local", "Test User", "user", "test-session"
    )
    no_proof = _request(local_fs_client, "worker-a")
    other_worker = _request(
        local_fs_client, "worker-b", headers=_presence(local_fs_client, db_engine, "worker-a")
    )

    assert no_proof.status_code == other_worker.status_code == 403
    assert no_proof.json() == other_worker.json() == {"detail": "Kein Zugriff auf diesen Rechner"}


def test_admin_can_list_worker_without_presence_proof(local_fs_client, monkeypatch):
    from marathon.server.api import local_fs

    result = {"path": "D:\\", "parent": "", "entries": [], "total_count": 0, "truncated": False}
    monkeypatch.setattr(local_fs, "read_fs_request", lambda _connection, _request_id: {
        "worker_id": "worker-a", "result": result, "error": None, "expires_at": None,
    })

    response = _request(local_fs_client, "worker-a", "D:\\")

    assert response.status_code == 200
    assert response.json() == {**result, "worker_id": "worker-a"}


def test_server_worker_and_unknown_worker_are_rejected(local_fs_client):
    server_worker = _request(local_fs_client, "server-worker")
    unknown = _request(local_fs_client, "missing-worker")

    assert server_worker.status_code == 403
    assert server_worker.json() == {"detail": "Kein Zugriff auf diesen Rechner"}
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Rechner nicht gefunden"}


def test_unapproved_worker_is_rejected(local_fs_client):
    response = _request(local_fs_client, "worker-pending")

    assert response.status_code == 403
    assert response.json() == {"detail": "Dieser Worker wartet auf Freigabe durch einen Administrator"}


@pytest.mark.parametrize("path", [r"\\server\share", "C:", r"C:\..", "x"])
def test_invalid_local_paths_are_rejected(local_fs_client, path):
    response = _request(local_fs_client, "worker-a", path)

    assert response.status_code == 422
    assert response.json() == {"detail": "Nur Laufwerke dieses Rechners, z. B. D:\\Ingest"}


def test_worker_result_is_returned_with_worker_id(local_fs_client, db_engine, monkeypatch):
    from marathon.server.api import local_fs

    threads = []
    accepted = []
    create = local_fs._create_request

    def create_and_respond(engine, worker_id, path, include_files):
        request_id = create(engine, worker_id, path, include_files)

        def write_result():
            with db_engine.begin() as result_connection:
                accepted.append(store_fs_result(
                    result_connection, request_id, worker_id, datetime.now(timezone.utc),
                    {"path": path, "parent": "", "entries": [{"name": "Ingest"}],
                     "total_count": 1, "truncated": False}, None,
                ))

        thread = Thread(target=write_result)
        threads.append(thread)
        thread.start()
        return request_id

    monkeypatch.setattr(local_fs, "_create_request", create_and_respond)
    response = _request(local_fs_client, "worker-a", "D:/Ingest/", include_files="false")
    for thread in threads:
        thread.join(timeout=2)
        assert not thread.is_alive()
    assert accepted == [True]

    assert response.status_code == 200
    assert response.json() == {
        "path": r"D:\Ingest", "parent": "", "entries": [{"name": "Ingest"}],
        "total_count": 1, "truncated": False, "worker_id": "worker-a",
    }
    _wait_for_no_requests(db_engine)


@pytest.mark.parametrize(("error", "status", "detail"), [
    ("not_found", 404, "Ordner nicht gefunden: D:\\Ingest"),
    ("no_access", 403, "Kein Zugriff auf D:\\Ingest"),
    ("unreadable", 502, "Ordner nicht lesbar: D:\\Ingest"),
    ("busy", 504, "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"),
])
def test_worker_errors_are_translated(local_fs_client, monkeypatch, error, status, detail):
    from marathon.server.api import local_fs

    monkeypatch.setattr(local_fs, "read_fs_request", lambda _connection, _request_id: {
        "worker_id": "worker-a", "result": None, "error": error, "expires_at": None,
    })
    response = _request(local_fs_client, "worker-a", r"D:\Ingest")

    assert response.status_code == status
    assert response.json() == {"detail": detail}


def test_unreadable_drives_has_specific_message(local_fs_client, monkeypatch):
    from marathon.server.api import local_fs

    monkeypatch.setattr(local_fs, "read_fs_request", lambda _connection, _request_id: {
        "worker_id": "worker-a", "result": None, "error": "unreadable", "expires_at": None,
    })
    response = _request(local_fs_client, "worker-a", "")

    assert response.status_code == 502
    assert response.json() == {"detail": "Laufwerke nicht lesbar"}


def test_timeout_returns_504_and_deletes_request(local_fs_client, db_engine, monkeypatch):
    from marathon.server.api import local_fs

    monkeypatch.setattr(local_fs, "fs_request_timeout_s", 0.1)
    response = _request(local_fs_client, "worker-a")

    assert response.status_code == 504
    assert response.json() == {
        "detail": "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"
    }
    _wait_for_no_requests(db_engine)


def test_presence_is_only_authorized_for_matching_worker(local_fs_client, db_engine, monkeypatch):
    user = AuthUser("test-user", "user@test.local", "Test User", "user", "test-session")
    app = local_fs_client.app
    app.dependency_overrides[current_user] = lambda: user
    proof = _presence(local_fs_client, db_engine)
    from marathon.server.api import local_fs
    monkeypatch.setattr(local_fs, "fs_request_timeout_s", 0.1)

    allowed = _request(local_fs_client, "worker-a", headers=proof)
    denied = _request(local_fs_client, "worker-b", headers=proof)

    assert allowed.status_code == 504
    assert denied.status_code == 403
    assert denied.json() == {"detail": "Kein Zugriff auf diesen Rechner"}


def test_shutdown_cancels_wait_and_deletes_request(local_fs_client, db_engine):
    local_fs_client.app.state.shutdown_event.set()

    response = _request(local_fs_client, "worker-a")

    assert response.status_code == 504
    assert response.json() == {"detail": "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"}
    _wait_for_no_requests(db_engine)


def test_disconnect_cancels_wait_and_deletes_request(local_fs_client, db_engine, monkeypatch):
    from starlette.requests import Request

    async def disconnected(_request):
        return True

    monkeypatch.setattr(Request, "is_disconnected", disconnected)
    response = _request(local_fs_client, "worker-a")

    assert response.status_code == 504
    assert response.json() == {"detail": "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"}
    _wait_for_no_requests(db_engine)


def test_server_worker_is_rejected_before_invalid_path_validation(local_fs_client):
    response = _request(local_fs_client, "server-worker", "C:")

    assert response.status_code == 403
    assert response.json() == {"detail": "Kein Zugriff auf diesen Rechner"}


@pytest.mark.parametrize(("return_result", "expected_status"), [(True, 200), (False, 504)])
def test_response_does_not_wait_for_background_deletion(
    local_fs_client, db_engine, monkeypatch, return_result, expected_status
):
    from marathon.server.api import local_fs

    if return_result:
        result = {"path": "", "parent": None, "entries": [], "total_count": 0, "truncated": False}
        monkeypatch.setattr(local_fs, "read_fs_request", lambda _connection, _request_id: {
            "worker_id": "worker-a", "result": result, "error": None, "expires_at": None,
        })
    else:
        monkeypatch.setattr(local_fs, "fs_request_timeout_s", 0.15)

    deletion_started = Event()
    allow_deletion = Event()
    deletion_finished = Event()
    delete = local_fs._delete_request

    def blocked_delete(engine, request_id):
        deletion_started.set()
        if not allow_deletion.wait(10):
            raise RuntimeError("Test did not release the deletion gate")
        delete(engine, request_id)
        deletion_finished.set()

    monkeypatch.setattr(local_fs, "_delete_request", blocked_delete)
    response_ready = Event()
    responses = []

    def send_request():
        responses.append(_request(local_fs_client, "worker-a"))
        response_ready.set()

    request_thread = Thread(target=send_request, name="local-fs-blocked-delete", daemon=True)
    started_at = monotonic()
    request_thread.start()
    try:
        assert deletion_started.wait(5), "Löschung wurde nicht im Hintergrund gestartet"
        assert response_ready.wait(2), "Antwort wartete auf die blockierte Löschung"
        assert monotonic() - started_at < 2
        assert responses[0].status_code == expected_status
        assert not deletion_finished.is_set()
    finally:
        allow_deletion.set()

    request_thread.join(timeout=5)
    assert not request_thread.is_alive()
    assert deletion_finished.wait(5), "Löschaufruf wurde nach Freigabe nicht beendet"
    _wait_for_no_requests(db_engine)


def test_wait_failure_still_deletes_request(local_fs_client, db_engine, monkeypatch):
    from marathon.server.api import local_fs

    async def fail_wait(*_args):
        raise RuntimeError("simulated wait failure")

    monkeypatch.setattr(local_fs, "_run_threadpool_until", fail_wait)
    with pytest.raises(RuntimeError, match="simulated wait failure"):
        _request(local_fs_client, "worker-a")

    _wait_for_no_requests(db_engine)


def test_background_delete_failure_is_logged_and_consumed(local_fs_client, monkeypatch, caplog):
    from marathon.server.api import local_fs

    result = {"path": "", "parent": None, "entries": [], "total_count": 0, "truncated": False}
    monkeypatch.setattr(local_fs, "read_fs_request", lambda _connection, _request_id: {
        "worker_id": "worker-a", "result": result, "error": None, "expires_at": None,
    })
    delete = local_fs._delete_request
    deletion_finished = Event()

    def fail_after_deleting(engine, request_id):
        try:
            delete(engine, request_id)
            raise RuntimeError("simulated background delete failure")
        finally:
            deletion_finished.set()

    monkeypatch.setattr(local_fs, "_delete_request", fail_after_deleting)
    unhandled = []
    original_handler = asyncio.BaseEventLoop.call_exception_handler

    def capture_unhandled(loop, context):
        unhandled.append(context)
        original_handler(loop, context)

    monkeypatch.setattr(asyncio.BaseEventLoop, "call_exception_handler", capture_unhandled)
    response = _request(local_fs_client, "worker-a")

    assert response.status_code == 200
    assert deletion_finished.wait(5)
    deadline = monotonic() + 2
    while "Could not delete local filesystem request" not in caplog.text and monotonic() < deadline:
        sleep(0.01)
    assert "Could not delete local filesystem request" in caplog.text
    assert "simulated background delete failure" in caplog.text
    assert unhandled == []
