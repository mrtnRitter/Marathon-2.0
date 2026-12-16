"""Tests for resolving server-side share paths."""

# IMPORTS
from contextlib import nullcontext
from threading import Event
from types import SimpleNamespace

import pytest

from marathon.common.share_mount import ShareMountUnavailable


# FIXTURES
@pytest.fixture
def share_settings(monkeypatch):
    """Provide an engine and controlled registered servers and credentials."""
    from marathon.server import share_access

    connection = object()
    engine = SimpleNamespace(connect=lambda: nullcontext(connection))
    servers = [{"name": "Server", "address": "SRV"}]
    credentials = {"srv": {"username": "alice", "password": "example-password"}}
    monkeypatch.setattr(share_access, "get_file_servers", lambda connection: servers)
    monkeypatch.setattr(share_access, "get_share_credentials", lambda connection: credentials)
    return share_access, engine, credentials


# TESTS
def test_windows_logs_into_registered_server_and_keeps_path(share_settings, monkeypatch):
    access, engine, _ = share_settings
    calls = []
    stop = Event()
    monkeypatch.setattr(access, "_os", "nt")
    monkeypatch.setattr(access, "ensure_login", lambda *args, **kwargs: calls.append((args, kwargs)))
    path = r"\\srv\media\a\b"

    assert access.server_share_path(engine, path, timeout_s=12, stop=stop) == path
    assert calls == [(("srv", "alice", "example-password"), {"timeout_s": 12, "stop": stop})]


def test_linux_mounts_share_and_maps_tail(share_settings, monkeypatch, tmp_path):
    access, engine, _ = share_settings
    calls = []
    stop = Event()
    monkeypatch.setattr(access, "_os", "linux")
    monkeypatch.setattr(access, "ensure_mount", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(access, "local_share_path", lambda host, share: tmp_path / host / share)

    assert access.server_share_path(engine, r"\\srv\media/a\b", stop=stop) == str(tmp_path / "srv/media/a/b")
    assert calls == [(("srv", "media", "alice", "example-password"), {"timeout_s": 30, "stop": stop})]


@pytest.mark.parametrize("platform", ["nt", "linux"])
def test_path_without_unc_is_unchanged(monkeypatch, platform):
    from marathon.server import share_access

    monkeypatch.setattr(share_access, "_os", platform)
    assert share_access.server_share_path(None, "/local/path") == "/local/path"


@pytest.mark.parametrize(
    ("host", "reason"), [("other", "Dateiserver nicht eingetragen"), ("srv", "Zugangsdaten fehlen")],
)
def test_linux_rejects_unregistered_server_or_missing_credentials(share_settings, monkeypatch, host, reason):
    access, engine, credentials = share_settings
    monkeypatch.setattr(access, "_os", "linux")
    monkeypatch.setattr(access, "ensure_mount", lambda *args, **kwargs: pytest.fail("mount must not start"))
    credentials.clear()

    with pytest.raises(ShareMountUnavailable, match=reason):
        access.server_share_path(engine, rf"\\{host}\media")


def test_linux_rejects_unc_tail_that_leaves_the_share(share_settings, monkeypatch):
    from marathon.common.share_login import ShareLoginFailed

    access, engine, _ = share_settings
    monkeypatch.setattr(access, "_os", "linux")
    monkeypatch.setattr(access, "ensure_mount", lambda *args, **kwargs: pytest.fail("mount must not start"))

    with pytest.raises(ShareLoginFailed) as raised:
        access.server_share_path(engine, r"\\srv\media\..\other")
    assert raised.value.error_number == 87
