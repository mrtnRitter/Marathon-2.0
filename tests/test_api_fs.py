"""Tests for the registered file-server entries API."""

# IMPORTS
from datetime import datetime, timezone
import json
import os
from types import SimpleNamespace
from threading import Event
from time import monotonic

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import sign_in

from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
from marathon.common.share_mount import ShareMountUnavailable
from marathon.server.api import fs
from marathon.server.app import create_app


# CONFIG
_invalid_path_detail = "Nur Freigaben der eingetragenen Dateiserver"
_non_windows_detail = "Freigaben lassen sich nur auf einem Windows- oder Linux-Server anzeigen"


# FIXTURES
@pytest.fixture
def api_client(db_engine):
    """Provide an authenticated API client with one registered file server."""
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES (:key, CAST(:value AS jsonb))"),
            {
                "key": "folder_dialog.servers",
                "value": json.dumps([{"name": "Server", "address": "srv"}]),
            },
        )
    app = create_app(engine=db_engine)
    sign_in(app)
    with TestClient(app) as client:
        yield client


# TESTS
@pytest.mark.parametrize(
    "path",
    [
        r"\\other",
        r"C:\\media",
        r"\\?\C:\Windows",
        r"\\?\UNC\srv\share",
        "relative",
        "/media",
        "",
        r"\\",
        r"\\srv\\share",
    ],
)
def test_rejects_unregistered_or_non_unc_paths_before_platform_check(api_client, monkeypatch, path):
    monkeypatch.setattr(fs, "os_name", "linux")

    response = api_client.get("/api/v1/fs/entries", params={"path": path})

    assert response.status_code == 422
    assert response.json()["detail"] == _invalid_path_detail


@pytest.mark.parametrize(
    "path",
    [
        r"\\srv\share\..\secret",
        "//srv/share/../secret",
        r"\\srv\share\.. \secret",
    ],
)
def test_rejects_paths_that_escape_registered_share(api_client, monkeypatch, path):
    monkeypatch.setattr(fs, "os_name", "nt")
    listed_paths = []
    monkeypatch.setattr(fs, "_list_entries", lambda path, include_files: listed_paths.append(path) or [])

    response = api_client.get("/api/v1/fs/entries", params={"path": path})

    assert response.status_code == 422
    assert response.json()["detail"] == _invalid_path_detail
    assert listed_paths == []


def test_registered_server_requires_windows_or_linux(api_client, monkeypatch):
    monkeypatch.setattr(fs, "os_name", "posix")
    monkeypatch.setattr(fs._executor, "submit", lambda *args, **kwargs: pytest.fail("executor must not start"))

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\SRV"})

    assert response.status_code == 422
    assert response.json()["detail"] == _non_windows_detail


def test_lists_registered_server_shares_and_normalizes_path(api_client, monkeypatch):
    monkeypatch.setattr(fs, "os_name", "nt")
    monkeypatch.setattr(
        fs,
        "_list_shares",
        lambda host: ([{"name": "Media"}, {"name": "Archive"}], False),
    )

    response = api_client.get("/api/v1/fs/entries", params={"path": "  //SRV///  "})

    assert response.status_code == 200
    assert response.json() == {
        "path": r"\\SRV",
        "parent": None,
        "entries": [
            {
                "name": "Archive",
                "path": r"\\SRV\Archive",
                "is_dir": True,
                "size": None,
                "modified_at": None,
                "ext": "",
            },
            {
                "name": "Media",
                "path": r"\\SRV\Media",
                "is_dir": True,
                "size": None,
                "modified_at": None,
                "ext": "",
            },
        ],
        "total_count": 2,
        "truncated": False,
    }


def test_lists_entries_with_metadata_and_unc_parents(api_client, monkeypatch, tmp_path):
    root = tmp_path / "media"
    child = root / "child"
    root.mkdir()
    child.mkdir()
    (root / "z.MP4").write_bytes(b"video")
    (root / "A.txt").write_bytes(b"text")
    (root / "B").mkdir()
    file_path = root / "A.txt"
    modified = 1_700_000_000
    file_path.touch()
    os.utime(file_path, (modified, modified))
    native_paths = {
        r"\\srv\media": root,
        r"\\srv\media\child": child,
    }
    monkeypatch.setattr(fs, "os_name", "nt")
    monkeypatch.setattr(fs, "_native_path", lambda path: str(native_paths[path]))

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv\media"})
    assert response.status_code == 200
    body = response.json()
    assert body["path"] == r"\\srv\media"
    assert body["parent"] == r"\\srv"
    assert [entry["name"] for entry in body["entries"]] == ["B", "child", "A.txt", "z.MP4"]
    assert [entry["path"] for entry in body["entries"]] == [
        r"\\srv\media\B",
        r"\\srv\media\child",
        r"\\srv\media\A.txt",
        r"\\srv\media\z.MP4",
    ]
    assert body["entries"][0]["is_dir"] is True
    assert body["entries"][0]["size"] is None
    assert body["entries"][0]["modified_at"] is not None
    assert body["entries"][0]["ext"] == ""
    file_entry = body["entries"][2]
    assert file_entry["is_dir"] is False
    assert file_entry["size"] == 4
    assert file_entry["modified_at"] == datetime.fromtimestamp(modified, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    assert file_entry["ext"] == ".txt"
    assert body["entries"][3]["ext"] == ".mp4"
    assert body["total_count"] == 4
    assert body["truncated"] is False

    deeper = api_client.get(
        "/api/v1/fs/entries", params={"path": r"\\srv\media\child"}
    )
    assert deeper.status_code == 200
    assert deeper.json()["parent"] == r"\\srv\media"


def test_include_files_false_counts_only_directories(api_client, monkeypatch, tmp_path):
    (tmp_path / "folder").mkdir()
    (tmp_path / "document.txt").write_text("file", encoding="utf-8")
    monkeypatch.setattr(fs, "os_name", "nt")
    monkeypatch.setattr(fs, "_native_path", lambda path: str(tmp_path))

    response = api_client.get(
        "/api/v1/fs/entries",
        params={"path": r"\\srv\media", "include_files": "false"},
    )

    assert response.status_code == 200
    assert [entry["name"] for entry in response.json()["entries"]] == ["folder"]
    assert response.json()["total_count"] == 1
    assert response.json()["truncated"] is False


def test_listing_caps_sorted_entries_but_reports_full_count(api_client, monkeypatch, tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "a").mkdir()
    (tmp_path / "c.txt").write_text("c", encoding="utf-8")
    monkeypatch.setattr(fs, "os_name", "nt")
    monkeypatch.setattr(fs, "_native_path", lambda path: str(tmp_path))
    monkeypatch.setattr(fs, "max_entries", 2)

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv\media"})

    assert response.status_code == 200
    body = response.json()
    assert [entry["name"] for entry in body["entries"]] == ["a", "b"]
    assert body["total_count"] == 3
    assert body["truncated"] is True


def test_hanging_listing_returns_504_within_timeout(api_client, monkeypatch):
    never_set = Event()
    monkeypatch.setattr(fs, "os_name", "nt")
    monkeypatch.setattr(fs, "list_timeout_s", 0.05)
    monkeypatch.setattr(fs, "_list_entries", lambda path, include_files: (never_set.wait(0.5), []))
    started = monotonic()

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv\media"})

    assert response.status_code == 504
    assert response.json()["detail"] == r"Ordner antwortet nicht: \\srv\media"
    assert monotonic() - started < 0.4


def test_filesystem_and_share_errors_keep_status_and_messages(api_client, monkeypatch):
    monkeypatch.setattr(fs, "os_name", "nt")
    cases = (
        (PermissionError("denied"), 403, r"Kein Zugriff auf \\srv\media"),
        (FileNotFoundError("missing"), 404, r"Ordner nicht gefunden: \\srv\media"),
        (OSError("failure"), 502, r"Ordner nicht lesbar: \\srv\media"),
    )
    for error, status, detail in cases:
        def raise_error(path, include_files, error=error):
            raise error

        monkeypatch.setattr(fs, "_list_entries", raise_error)
        response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv\media"})
        assert response.status_code == status
        assert response.json()["detail"] == detail

    share_cases = (
        (PermissionError("denied"), 403, r"Kein Zugriff auf \\srv"),
        (FileNotFoundError("missing"), 404, r"Rechner nicht gefunden: \\srv"),
        (OSError("failure"), 502, r"Freigaben nicht lesbar: \\srv"),
    )
    for error, status, detail in share_cases:
        def raise_share_error(host, error=error):
            raise error

        monkeypatch.setattr(fs, "_list_shares", raise_share_error)
        response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv"})
        assert response.status_code == status
        assert response.json()["detail"] == detail


def test_path_is_required(api_client):
    response = api_client.get("/api/v1/fs/entries")

    assert response.status_code == 422


def test_nested_path_keeps_watchfolder_validation(api_client, monkeypatch):
    monkeypatch.setattr(fs, "os_name", "nt")
    monkeypatch.setattr(fs, "validate_path", lambda path: "Pfadregel greift")

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv\share"})

    assert response.status_code == 422
    assert response.json()["detail"] == "Pfadregel greift"


def test_visible_shares_excludes_special_shares_and_sorts():
    result = fs._visible_shares(
        [("Media", 0), ("C$", 0x80000000), ("print", 1), ("IPC$", 0x80000003), ("archiv", 0)],
        "srv",
    )

    assert result == [
        {"name": "archiv", "path": r"\\srv\archiv"},
        {"name": "Media", "path": r"\\srv\Media"},
    ]


def test_list_entries_does_not_follow_directory_symlinks(monkeypatch, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    link = tmp_path / "linked"
    link.symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(fs, "_native_path", lambda path: str(tmp_path))

    entries = fs._list_entries(r"\\srv\share", True)

    linked = next(entry for entry in entries if entry["name"] == "linked")
    assert linked["is_dir"] is False
    assert linked["size"] is not None
    assert all(entry["name"] != "secret.txt" for entry in entries)


def test_list_entries_skips_unreadable_items(monkeypatch):
    class Entry:
        def __init__(self, name, *, is_directory=False, unreadable=False):
            self.name = name
            self.is_directory = is_directory
            self.unreadable = unreadable

        def is_dir(self, *, follow_symlinks):
            assert follow_symlinks is False
            if self.unreadable:
                raise OSError("unreadable")
            return self.is_directory

        def stat(self, *, follow_symlinks):
            assert follow_symlinks is False
            if self.unreadable:
                raise OSError("unreadable")
            return SimpleNamespace(st_size=3, st_mtime=0)

    class Scan:
        def __enter__(self):
            return iter((Entry("bad", unreadable=True), Entry("good.txt")))

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(fs, "_native_path", lambda path: "native")
    monkeypatch.setattr(fs.os, "scandir", lambda path: Scan())

    result = fs._list_entries(r"\srv\share", True)

    assert [entry["name"] for entry in result] == ["good.txt"]
    assert result[0]["size"] == 3
    assert result[0]["ext"] == ".txt"


def test_old_dirs_endpoint_is_removed(api_client):
    response = api_client.get("/api/v1/fs/dirs", params={"path": r"\\srv"})

    assert response.status_code == 404


# FILE SERVER CREDENTIALS

def _save_credentials(db_engine, credentials):
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('folder_dialog.credentials', CAST(:value AS jsonb)) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"),
            {"value": json.dumps(credentials)},
        )


def test_file_server_login_runs_before_listing_and_does_not_leak_credentials(api_client, db_engine, monkeypatch, caplog):
    from marathon.server.api import fs

    _save_credentials(db_engine, {"srv": {"username": "DOMAIN\\alice", "password": "secret-value"}})
    monkeypatch.setattr(fs, "os_name", "nt")
    calls = []
    monkeypatch.setattr(fs, "ensure_login", lambda *args: calls.append(args))
    monkeypatch.setattr(fs, "_list_shares", lambda host: ([{"name": "Media"}], False))

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv"})

    assert response.status_code == 200, response.text
    assert calls == [("srv", "DOMAIN\\alice", "secret-value")]
    assert "secret-value" not in response.text
    assert "secret-value" not in caplog.text


@pytest.mark.parametrize(
    ("error_kind", "status", "detail"),
    [
        ("denied", 403, r"Kein Zugriff auf \\srv"),
        ("timeout", 504, r"Rechner antwortet nicht: \\srv"),
        ("failed", 502, r"Freigaben nicht lesbar: \\srv"),
    ],
)
def test_file_server_login_errors_use_existing_responses(api_client, db_engine, monkeypatch, error_kind, status, detail):
    from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
    from marathon.server.api import fs

    _save_credentials(db_engine, {"srv": {"username": "alice", "password": "secret-value"}})
    monkeypatch.setattr(fs, "os_name", "nt")

    def fail_login(server, username, password):
        if error_kind == "denied":
            raise ShareLoginDenied(server)
        raise ShareLoginFailed(server, 1460 if error_kind == "timeout" else 53)

    monkeypatch.setattr(fs, "ensure_login", fail_login)
    monkeypatch.setattr(fs, "_list_shares", lambda host: pytest.fail("listing must not start"))

    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\srv"})

    assert response.status_code == status, response.text
    assert response.json() == {"detail": detail}
    assert "secret-value" not in response.text


# LINUX SERVER
@pytest.fixture
def linux_credentials(db_engine, monkeypatch):
    """Configure test credentials for the Linux file dialog."""
    monkeypatch.setattr(fs, "os_name", "linux")
    _save_credentials(db_engine, {"srv": {"username": "alice", "password": "secret-value"}})


def test_linux_lists_registered_server_shares(api_client, linux_credentials, monkeypatch):
    def list_shares(host, username, password, *, timeout_s, stop):
        assert (host, username, password) == ("SRV", "alice", "secret-value")
        assert timeout_s == fs.list_timeout_s
        assert not stop.is_set()
        return ["Media", "Archive"]

    monkeypatch.setattr(fs, "list_shares", list_shares, raising=False)
    response = api_client.get("/api/v1/fs/entries", params={"path": r"\\SRV"})

    assert response.status_code == 200, response.text
    assert response.json() == {
        "path": r"\\SRV",
        "parent": None,
        "entries": [
            {"name": name, "path": rf"\\SRV\{name}", "is_dir": True,
             "size": None, "modified_at": None, "ext": ""}
            for name in ["Archive", "Media"]
        ],
        "total_count": 2,
        "truncated": False,
    }


def test_linux_lists_mounted_subfolder_with_unc_paths(api_client, linux_credentials, monkeypatch, tmp_path):
    from marathon.server import share_access

    mounted = tmp_path / "srv" / "media"
    folder = mounted / "a"
    folder.mkdir(parents=True)
    (folder / "clip.MP4").write_bytes(b"clip")

    def ensure_mount(host, share, username, password, *, timeout_s, stop):
        assert (host, share, username, password) == ("srv", "media", "alice", "secret-value")
        assert timeout_s == fs.list_timeout_s
        assert not stop.is_set()
        return mounted

    monkeypatch.setattr(share_access, "_os", "linux")
    monkeypatch.setattr(share_access, "ensure_mount", ensure_mount)
    monkeypatch.setattr(share_access, "local_share_path", lambda host, share: tmp_path / host / share)
    response = api_client.get("/api/v1/fs/entries", params={"path": "//srv/media/a"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["path"] == r"\\srv\media\a"
    assert body["parent"] == r"\\srv\media"
    assert [(entry["path"], entry["size"], entry["ext"]) for entry in body["entries"]] == [
        (r"\\srv\media\a\clip.MP4", 4, ".mp4"),
    ]


@pytest.mark.parametrize("path", [r"\\srv", r"\\srv\media\a"])
def test_linux_requires_credentials(api_client, monkeypatch, path):
    from marathon.server import share_access

    monkeypatch.setattr(fs, "os_name", "linux")
    monkeypatch.setattr(share_access, "_os", "linux")

    response = api_client.get("/api/v1/fs/entries", params={"path": path})

    assert response.status_code == 403
    assert response.json() == {"detail": f"Kein Zugriff auf {path}"}


@pytest.mark.parametrize(
    ("path", "error", "status", "message"),
    [
        (r"\\srv", ShareLoginDenied("srv"), 403, "Kein Zugriff auf"),
        (r"\\srv", ShareMountUnavailable("srv", "smbclient fehlt"), 502, "Freigaben nicht lesbar:"),
        (r"\\srv\media", ShareMountUnavailable("srv", "cifs-utils fehlt"), 502, "Ordner nicht lesbar:"),
        (r"\\srv\media", ShareLoginFailed("srv", 1460), 504, "Ordner antwortet nicht:"),
    ],
)
def test_linux_share_errors_preserve_status_and_message(
    api_client, linux_credentials, monkeypatch, path, error, status, message
):
    from marathon.server import share_access

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(share_access, "_os", "linux")
    monkeypatch.setattr(share_access, "ensure_mount", fail)
    monkeypatch.setattr(fs, "list_shares", fail)
    response = api_client.get("/api/v1/fs/entries", params={"path": path})

    assert response.status_code == status, response.text
    assert response.json() == {"detail": f"{message} {path}"}


@pytest.mark.parametrize("path", [r"\\srv", r"\\srv\media"])
def test_linux_listing_timeout_signals_stop(api_client, linux_credentials, monkeypatch, path):
    from marathon.server import share_access

    stopped = Event()

    def hang(*args, stop, **kwargs):
        if stop.wait(1.5):
            stopped.set()
        raise ShareLoginFailed("srv", 995)

    monkeypatch.setattr(fs, "list_timeout_s", 0.15)
    monkeypatch.setattr(fs, "list_shares", hang)
    monkeypatch.setattr(share_access, "_os", "linux")
    monkeypatch.setattr(share_access, "ensure_mount", hang)
    started = monotonic()
    response = api_client.get("/api/v1/fs/entries", params={"path": path})

    assert monotonic() - started < 0.8
    assert response.status_code == 504
    assert stopped.wait(0.5)
