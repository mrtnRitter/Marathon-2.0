"""Verify that settings changes release Linux mounts without delaying PUT."""

# IMPORTS
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from unittest.mock import Mock

import pytest

from marathon.server import share_access
from marathon.server.api import settings as settings_api
from test_api_settings import api_client, put_settings, settings


# CONFIG
_server = {"name": "Filer", "address": "Srv", "username": "test-user", "password": "test-old"}


# FUNC
@pytest.fixture
def _release_mounts(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setattr(share_access, "_os", "linux")
    release = Mock()
    monkeypatch.setattr(share_access, "release_mounts", release, raising=False)
    return release


def test_release_mounts_uses_exact_server_spellings(tmp_path: Path, _release_mounts: Mock) -> None:
    """Release the configured spelling first and deduplicate only exact aliases."""
    mountinfo = tmp_path / "mountinfo"
    mountpoints = [
        "/mnt/marathon/SRV/media", r"/mnt/marathon/srv/a\040b", "/mnt/marathon/other/x",
        "/mnt/marathon/SRV/archive", "/mnt/marathon/SrV", "/mnt/marathon/SrV/a/b",
    ]
    mountinfo.write_text("".join(f"1 0 0:1 / {point} rw - cifs none rw\n" for point in mountpoints))

    share_access.release_server_mounts("srv", mountinfo)

    assert [call.args for call in _release_mounts.call_args_list] == [("srv",), ("SRV",)]


def test_release_mounts_decodes_mountinfo_field(tmp_path: Path, _release_mounts: Mock) -> None:
    """Decode a server spelling before matching and passing it to the release helper."""
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(r"1 0 0:1 / /mnt/marathon/SRV\040NAME/media rw - cifs none rw" + "\n")

    share_access.release_server_mounts("srv name", mountinfo)

    assert [call.args for call in _release_mounts.call_args_list] == [("srv name",), ("SRV NAME",)]


@pytest.mark.parametrize(("platform", "expected"), [("linux", [("srv",)]), ("nt", [])])
def test_release_mounts_without_mountinfo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _release_mounts: Mock,
    platform: str, expected: list[tuple[str]],
) -> None:
    """An unreadable file leaves only the given name on Linux and no work elsewhere."""
    monkeypatch.setattr(share_access, "_os", platform)

    share_access.release_server_mounts("srv", tmp_path / "missing")

    assert [call.args for call in _release_mounts.call_args_list] == expected


def test_release_mounts_continues_after_release_error(tmp_path: Path, _release_mounts: Mock) -> None:
    """An unexpected release failure must not escape or skip the other spelling."""
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("1 0 0:1 / /mnt/marathon/SRV/media rw - cifs none rw\n")
    _release_mounts.side_effect = [OSError("test release failure"), None]

    share_access.release_server_mounts("srv", mountinfo)

    assert [call.args for call in _release_mounts.call_args_list] == [("srv",), ("SRV",)]


@pytest.fixture
def _release_threads(api_client, monkeypatch: pytest.MonkeyPatch):
    assert put_settings(api_client, [_server]).status_code == 200
    monkeypatch.setattr(settings_api, "os_name", "linux")
    threads: list[Thread] = []

    def make_thread(**kwargs):
        thread = Thread(**kwargs)
        threads.append(thread)
        return thread

    monkeypatch.setattr(settings_api, "Thread", make_thread)
    yield threads
    for thread in threads:
        thread.join(timeout=2)
        assert not thread.is_alive()


@pytest.mark.parametrize(
    ("servers", "platform", "domains", "status", "expected"),
    [
        ([{**_server, "address": "srv", "password": "test-new"}], "linux", [], 200, ["Srv"]),
        ([{**_server, "username": "test-new-user"}], "linux", [], 200, ["Srv"]),
        ([_server], "linux", [], 200, []),
        ([], "linux", [], 200, ["Srv"]),
        ([{**_server, "password": "test-new"}], "nt", [], 200, []),
        ([{**_server, "password": "test-new"}], "linux", ["invalid"], 422, []),
    ],
    ids=["password", "username", "unchanged", "removed", "windows", "invalid"],
)
def test_put_settings_releases_changed_old_credentials(
    api_client, monkeypatch, _release_threads, servers, platform, domains, status, expected,
) -> None:
    """Dispatch exactly once per changed old credential after a successful Linux PUT."""
    monkeypatch.setattr(settings_api, "os_name", platform)
    called = Event()
    release = Mock(side_effect=lambda address: called.set())
    monkeypatch.setattr(settings_api, "release_server_mounts", release, raising=False)

    response = put_settings(api_client, servers, allowed_domains=domains)

    assert response.status_code == status
    if expected:
        assert called.wait(2), "release was not called"
    assert len(_release_threads) == len(expected)
    for thread in _release_threads:
        assert thread.daemon and thread.name == "marathon-release-mounts"
        thread.join(timeout=2)
        assert not thread.is_alive()
    assert [call.args for call in release.call_args_list] == [(address,) for address in expected]


def test_put_settings_does_not_wait_for_release(api_client, monkeypatch, _release_threads) -> None:
    """Return the unchanged PUT response while release is still blocked."""
    started, unblock, finished = Event(), Event(), Event()

    def release(address: str) -> None:
        started.set()
        unblock.wait(5)
        finished.set()

    monkeypatch.setattr(settings_api, "release_server_mounts", release, raising=False)
    try:
        begin = monotonic()
        response = put_settings(api_client, [{**_server, "password": "test-new"}])
        assert monotonic() - begin < 2
        assert response.status_code == 200
        assert response.json() == settings([{
            "name": "Filer", "address": "Srv", "username": "test-user", "has_password": True,
        }])
        assert started.wait(2)
        assert not finished.is_set()
    finally:
        unblock.set()
