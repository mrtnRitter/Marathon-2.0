from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any

import pytest

from marathon.worker import fs_listing


def test_drive_listing_adds_unc_only_for_mapped_drives(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fs_listing, "_list_drives", lambda: ["Z:\\", "C:\\"])
    monkeypatch.setattr(
        fs_listing,
        "_mapped_unc",
        lambda drive: "\\\\server\\share" if drive == "Z:" else None,
    )

    result = fs_listing.list_local("", True)

    assert result["entries"] == [
        {
            "name": "C:", "path": "C:\\", "is_dir": True, "size": None,
            "modified_at": None, "ext": "",
        },
        {
            "name": "Z:", "path": "Z:\\", "is_dir": True, "size": None,
            "modified_at": None, "ext": "", "unc": "\\\\server\\share",
        },
    ]


def _set_api(monkeypatch: pytest.MonkeyPatch, api: Any) -> None:
    class Library:
        pass

    library = Library()
    library.WNetGetConnectionW = api
    monkeypatch.setattr(fs_listing.os, "name", "nt")
    monkeypatch.setattr(fs_listing.ctypes, "WinDLL", lambda name, **kwargs: library, raising=False)


def test_mapped_unc_accepts_disconnected_mapping_and_strips_trailing_slash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def get_connection(_drive: str, remote: Any, _size: Any) -> int:
        remote.value = "\\\\server\\share\\"
        return 1201

    _set_api(monkeypatch, get_connection)

    assert fs_listing._mapped_unc("Z:") == "\\\\server\\share"


def test_mapped_unc_ignores_other_error_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    def get_connection(_drive: str, _remote: Any, _size: Any) -> int:
        return 5

    _set_api(monkeypatch, get_connection)
    monkeypatch.setattr(fs_listing, "_list_drives", lambda: ["Z:\\"])

    result = fs_listing.list_local("", True)

    assert len(result["entries"]) == 1
    assert "unc" not in result["entries"][0]


def test_drive_listing_survives_connection_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    def get_connection(_drive: str, _remote: Any, _size: Any) -> int:
        raise OSError("connection lookup failed")

    _set_api(monkeypatch, get_connection)
    monkeypatch.setattr(fs_listing, "_list_drives", lambda: ["C:\\", "Z:\\"])

    result = fs_listing.list_local("", True)

    assert [entry["name"] for entry in result["entries"]] == ["C:", "Z:"]
    assert all("unc" not in entry for entry in result["entries"])


def test_mapped_unc_rejects_names_without_unc_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    def get_connection(_drive: str, remote: Any, _size: Any) -> int:
        remote.value = "server\\share"
        return 0

    _set_api(monkeypatch, get_connection)

    assert fs_listing._mapped_unc("Z:") is None


def test_mapped_unc_does_not_call_windows_api_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_call(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("Windows network API must not be loaded off Windows")

    monkeypatch.setattr(fs_listing.os, "name", "posix")
    monkeypatch.setattr(fs_listing.ctypes, "WinDLL", unexpected_call, raising=False)

    assert fs_listing._mapped_unc("Z:") is None


def test_mapped_unc_retries_once_with_reported_buffer_size(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def get_connection(_drive: str, remote: Any, size_pointer: Any) -> int:
        size = ctypes.cast(size_pointer, ctypes.POINTER(wintypes.DWORD)).contents
        calls.append(len(remote))
        if len(calls) == 1:
            size.value = 2048
            return 234
        remote.value = "\\\\server\\share"
        return 0

    _set_api(monkeypatch, get_connection)

    assert fs_listing._mapped_unc("Z:") == "\\\\server\\share"
    assert calls == [1024, 2048]
