"""File-server reachability API tests."""

from datetime import datetime, timezone
import importlib
import socket
import threading
import time
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from auth_helpers import sign_in
from marathon.common.share_mount import ShareMountUnavailable
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.api import deps
from records import insert_records


settings_api = importlib.import_module("marathon.server.api.settings")
fs_api = importlib.import_module("marathon.server.api.fs")
fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


@pytest.fixture
def api_client(db_engine, tmp_path):
    """Provide an authenticated API client and its app."""
    insert_records(db_engine, fixed_now)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(app)
    with TestClient(app) as client:
        yield client


def check(client, **payload):
    return client.post("/api/v1/settings/file-servers/check", json=payload)


def test_file_server_check_is_admin_only(api_client, monkeypatch):
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: pytest.fail("network call"))
    api_client.app.dependency_overrides[deps.current_user] = lambda: AuthUser(
        "test-user", "user@test.local", "Test User", "user", "test-session"
    )

    response = check(api_client, address="fileserver")

    assert response.status_code == 403
    assert response.json()["detail"] == "Nur für Admins"


@pytest.mark.parametrize("address", ["", " ", "host name", "host/name", "host\\name", "host#", "a" * 254, "a" * 255, "x" * 256])
def test_file_server_check_rejects_invalid_address(api_client, monkeypatch, address):
    """Reject invalid addresses before any network operation."""
    unexpected_call = Mock(side_effect=AssertionError("network call"))
    monkeypatch.setattr(socket, "create_connection", unexpected_call)
    monkeypatch.setattr(settings_api, "list_shares", unexpected_call)
    monkeypatch.setattr(fs_api, "ensure_login", unexpected_call)
    monkeypatch.setattr(fs_api, "list_host_shares", unexpected_call)

    response = check(api_client, address=address)

    unexpected_call.assert_not_called()
    assert response.status_code == 422
    assert response.json()["detail"] == "Adresse ungültig"


def test_file_server_check_rejects_invalid_username(api_client):
    response = check(api_client, address="fileserver", username="bad/name")

    assert response.status_code == 422
    assert response.json()["detail"] == "Dateiserver fileserver: Benutzername ungültig"


@pytest.mark.parametrize("address", ["fileserver", "srv-01.example.local", " srv-01.example.local "])
def test_file_server_check_linux_success(api_client, monkeypatch, address):
    """Send a valid trimmed address to the connection check."""
    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(settings_api, "os_name", "linux", raising=False)
    connect = Mock(return_value=Connection())
    monkeypatch.setattr(socket, "create_connection", connect)

    response = check(api_client, address=address)

    assert response.status_code == 200
    assert response.json() == {"reachable": True, "detail": "Netzwerk erreichbar"}
    connect.assert_called_once_with((address.strip(), 445), timeout=settings_api.file_server_check_timeout_s)


def test_file_server_check_linux_connection_error(api_client, monkeypatch):
    monkeypatch.setattr(settings_api, "os_name", "linux", raising=False)
    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("Rechner antwortet nicht")),
    )

    response = check(api_client, address="fileserver", password="secret-value")

    assert response.status_code == 200
    assert response.json() == {"reachable": False, "detail": "Rechner antwortet nicht"}
    assert "secret-value" not in response.text


def test_file_server_check_linux_timeout_returns_promptly(api_client, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(settings_api, "os_name", "linux", raising=False)
    monkeypatch.setattr(settings_api, "file_server_check_timeout_s", 0.05, raising=False)

    def hang(*args, **kwargs):
        release.wait(1.5)
        raise TimeoutError("late result")

    monkeypatch.setattr(socket, "create_connection", hang)
    started = time.monotonic()
    try:
        response = check(api_client, address="fileserver")
    finally:
        release.set()

    assert time.monotonic() - started < 0.5
    assert response.status_code == 200
    assert response.json() == {"reachable": False, "detail": "Rechner antwortet nicht"}


def test_file_server_check_discards_hung_windows_share_listing(api_client, monkeypatch):
    started_work = threading.Event()
    release = threading.Event()
    worker_details = []
    monkeypatch.setattr(settings_api, "os_name", "nt", raising=False)
    monkeypatch.setattr(settings_api, "file_server_check_timeout_s", 0.05, raising=False)

    def hang(host):
        started_work.set()
        worker = threading.current_thread()
        worker_details.append((worker.name, worker.daemon))
        release.wait(1.5)
        return ([{"name": "Late"}], False)

    monkeypatch.setattr(fs_api, "list_host_shares", hang)
    started = time.monotonic()
    try:
        response = check(api_client, address="fileserver")
    finally:
        release.set()

    assert started_work.is_set()
    assert worker_details == [("marathon-file-server-check", True)]
    assert time.monotonic() - started < 0.5
    assert response.status_code == 200
    assert response.json() == {"reachable": False, "detail": "Rechner antwortet nicht"}


def test_file_server_check_stops_when_server_shuts_down(api_client, monkeypatch):
    started_work = threading.Event()
    release = threading.Event()
    result = []
    monkeypatch.setattr(settings_api, "os_name", "linux", raising=False)

    def hang(*args, **kwargs):
        started_work.set()
        release.wait(1.5)
        raise TimeoutError("late result")

    monkeypatch.setattr(socket, "create_connection", hang)
    request_thread = threading.Thread(target=lambda: result.append(check(api_client, address="fileserver")))
    request_thread.start()
    try:
        assert started_work.wait(0.5)
        api_client.app.state.shutdown_event.set()
        request_thread.join(0.5)
    finally:
        release.set()
        request_thread.join(1.0)

    assert not request_thread.is_alive()
    assert result[0].status_code == 200
    assert result[0].json() == {"reachable": False, "detail": "Rechner antwortet nicht"}


def test_file_server_check_windows_lists_shares(api_client, monkeypatch):
    calls = []
    monkeypatch.setattr(settings_api, "os_name", "nt", raising=False)
    monkeypatch.setattr(fs_api, "ensure_login", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(fs_api, "list_host_shares", lambda host: ([{"name": "Media"}, {"name": "Archive"}], False))

    response = check(api_client, address="fileserver", username="alice", password="secret-value")

    assert response.status_code == 200
    assert response.json() == {"reachable": True, "detail": "2 Freigaben"}
    assert len(calls) == 1
    assert calls[0][0] == ("fileserver", "alice", "secret-value")
    assert calls[0][1]["timeout_s"] == 10
    assert isinstance(calls[0][1]["stop"], threading.Event)
    assert "secret-value" not in response.text


def test_file_server_check_windows_login_error_is_reported(api_client, monkeypatch):
    monkeypatch.setattr(settings_api, "os_name", "nt", raising=False)

    def deny(server, username, password, **kwargs):
        raise fs_api.ShareLoginDenied(server)

    monkeypatch.setattr(fs_api, "ensure_login", deny)
    monkeypatch.setattr(fs_api, "list_host_shares", lambda host: pytest.fail("share listing after failed login"))

    response = check(api_client, address="fileserver", username="alice", password="secret-value")

    assert response.status_code == 200
    assert response.json() == {
        "reachable": False,
        "detail": "Anmeldung an fileserver fehlgeschlagen: Benutzername oder Passwort falsch",
    }
    assert "secret-value" not in response.text


def test_file_server_check_uses_saved_password_for_matching_address(api_client, monkeypatch):
    saved = api_client.put(
        "/api/v1/settings",
        json={
            "folder_dialog": {"servers": [{"name": "Files", "address": "fileserver", "username": "alice", "password": "secret-value"}]},
            "proxy": {"public_url": "https://localhost", "builtin": True, "trusted_proxies": []},
            "auth": {"allowed_domains": []},
        },
    )
    assert saved.status_code == 200

    calls = []
    monkeypatch.setattr(settings_api, "os_name", "nt", raising=False)
    monkeypatch.setattr(fs_api, "ensure_login", lambda server, username, password, **kwargs: calls.append((server, username, password)))
    monkeypatch.setattr(fs_api, "list_host_shares", lambda host: ([{"name": "Media"}], False))

    response = check(
        api_client,
        address="fileserver",
        username="alice",
        password=None,
        stored_address="FILESERVER",
    )

    assert response.status_code == 200
    assert response.json() == {"reachable": True, "detail": "1 Freigabe"}
    assert calls == [("fileserver", "alice", "secret-value")]
    assert "secret-value" not in response.text


def test_file_server_check_does_not_send_saved_password_to_edited_address(api_client, monkeypatch):
    saved = api_client.put(
        "/api/v1/settings",
        json={
            "folder_dialog": {"servers": [{"name": "Files", "address": "fileserver", "username": "alice", "password": "secret-value"}]},
            "proxy": {"public_url": "https://localhost", "builtin": True, "trusted_proxies": []},
            "auth": {"allowed_domains": []},
        },
    )
    assert saved.status_code == 200

    calls = []
    monkeypatch.setattr(settings_api, "os_name", "nt", raising=False)
    monkeypatch.setattr(fs_api, "ensure_login", lambda server, username, password, **kwargs: calls.append((server, username, password)))
    monkeypatch.setattr(fs_api, "list_host_shares", lambda host: ([{"name": "Media"}], False))

    response = check(
        api_client,
        address="other-fileserver",
        username="alice",
        password=None,
        stored_address="fileserver",
    )

    assert response.status_code == 200
    assert calls == [("other-fileserver", "alice", "")]
    assert "secret-value" not in response.text


@pytest.mark.parametrize(("shares", "detail"), [(["Media"], "1 Freigabe"), (["Media", "Archive"], "2 Freigaben")])
def test_credentialed_linux_check_lists_shares(api_client, monkeypatch, shares, detail):
    monkeypatch.setattr(settings_api, "os_name", "linux")

    def list_shares(address, username, password, *, timeout_s, stop):
        assert (address, username, password) == ("fileserver", "alice", "secret-value")
        assert timeout_s == 10
        assert not stop.is_set()
        return shares

    monkeypatch.setattr(settings_api, "list_shares", list_shares, raising=False)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: pytest.fail("unexpected TCP check"))
    response = check(api_client, address="fileserver", username="alice", password="secret-value")

    assert response.status_code == 200
    assert response.json() == {"reachable": True, "detail": detail}


def test_credentialed_linux_check_falls_back_without_smbclient(api_client, monkeypatch):
    from contextlib import nullcontext

    monkeypatch.setattr(settings_api, "os_name", "linux")
    calls = []

    def list_shares(host, *args, **kwargs):
        calls.append("smbclient")
        raise ShareMountUnavailable(host, "smbclient fehlt")

    def connect(address, *, timeout):
        assert address == ("fileserver", 445)
        assert 0 < timeout <= 10
        calls.append("tcp")
        return nullcontext()

    monkeypatch.setattr(settings_api, "list_shares", list_shares, raising=False)
    monkeypatch.setattr(socket, "create_connection", connect)
    response = check(api_client, address="fileserver", username="alice", password="secret-value")

    assert response.status_code == 200
    assert response.json() == {"reachable": True, "detail": "Netzwerk erreichbar · smbclient fehlt"}
    assert calls == ["smbclient", "tcp"]


def test_credentialed_linux_check_redacts_errors_without_falling_back(api_client, monkeypatch):
    monkeypatch.setattr(settings_api, "os_name", "linux")

    def list_shares(host, username, password, **kwargs):
        raise OSError(f"Zugriff verweigert: {password}")

    monkeypatch.setattr(settings_api, "list_shares", list_shares, raising=False)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: pytest.fail("unexpected TCP check"))
    response = check(api_client, address="fileserver", username="alice", password="secret-value")

    assert response.status_code == 200
    assert response.json() == {"reachable": False, "detail": "Zugriff verweigert: [redacted]"}


def test_credentialed_linux_check_passes_shutdown_to_share_listing(api_client, monkeypatch):
    stopped = threading.Event()
    monkeypatch.setattr(settings_api, "os_name", "linux")

    def list_shares(host, *args, stop, **kwargs):
        api_client.app.state.shutdown_event.set()
        if stop.wait(1.5):
            stopped.set()
        return ["Late"]

    def connect(*args, **kwargs):
        raise OSError("unexpected TCP check")

    monkeypatch.setattr(settings_api, "list_shares", list_shares, raising=False)
    monkeypatch.setattr(socket, "create_connection", connect)
    started = time.monotonic()
    response = check(api_client, address="fileserver", username="alice", password="secret-value")

    assert time.monotonic() - started < 0.8
    assert response.json() == {"reachable": False, "detail": "Rechner antwortet nicht"}
    assert stopped.wait(0.5)
