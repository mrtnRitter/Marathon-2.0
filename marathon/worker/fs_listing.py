# IMPORTS
from datetime import datetime, timezone
import ctypes
import os
import re
from typing import Any


# CONFIG
max_entries = 10_000
_drive_path_pattern = re.compile(r"^([A-Za-z]):\\(.*)$")
_drive_root_pattern = re.compile(r"^[A-Za-z]:\\$")
_buffer_chars = 1024


# FUNC
def _native_path(path: str) -> str:
    """Return a native path, allowing tests to map Windows paths locally."""
    return path


def _list_drives() -> list[str]:
    """Return local Windows drive roots."""
    if os.name != "nt":
        raise OSError("Drive listing requires Windows")
    listdrives = getattr(os, "listdrives", None)
    if listdrives is not None:
        return listdrives()

    from ctypes import wintypes

    get_logical_drive_strings = ctypes.WinDLL("kernel32", use_last_error=True).GetLogicalDriveStringsW
    get_logical_drive_strings.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
    get_logical_drive_strings.restype = wintypes.DWORD
    required = get_logical_drive_strings(0, None)
    if not required:
        error = ctypes.get_last_error()
        if error:
            raise OSError(error, "GetLogicalDriveStringsW failed")
        return []
    buffer = ctypes.create_unicode_buffer(required)
    written = get_logical_drive_strings(required, buffer)
    if not written:
        raise ctypes.WinError(ctypes.get_last_error())
    return [drive for drive in buffer[:written].split("\0") if drive]


def _mapped_unc(drive: str) -> str | None:
    """Return a mapped drive's UNC name, when available on Windows."""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        get_connection = ctypes.WinDLL("mpr", use_last_error=True).WNetGetConnectionW
        get_connection.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        get_connection.restype = wintypes.DWORD
        buffer_chars = _buffer_chars
        remote_name = ctypes.create_unicode_buffer(buffer_chars)
        size = wintypes.DWORD(buffer_chars)
        result = get_connection(drive, remote_name, ctypes.byref(size))
        if result == 234:
            buffer_chars = size.value
            remote_name = ctypes.create_unicode_buffer(buffer_chars)
            size = wintypes.DWORD(buffer_chars)
            result = get_connection(drive, remote_name, ctypes.byref(size))
        if result not in (0, 1201):
            return None
        unc = remote_name.value
        return unc.rstrip("\\") if unc.startswith("\\\\") else None
    except Exception:
        return None


def _normalize_path(path: str) -> str:
    """Normalize and validate a local Windows drive path."""
    if not isinstance(path, str):
        raise ValueError("Invalid local path")
    normalized = path.replace("/", "\\")
    if not normalized:
        return ""
    if not _drive_path_pattern.match(normalized):
        raise ValueError("Invalid local path")
    normalized = normalized[:3] + normalized[3:].rstrip("\\")
    match = _drive_path_pattern.fullmatch(normalized)
    if match is None:
        raise ValueError("Invalid local path")
    remainder = match.group(2)
    if remainder and any(section.rstrip(" .") in {"", ".", ".."} for section in remainder.split("\\")):
        raise ValueError("Invalid local path")
    return normalized


def _parent_path(path: str) -> str | None:
    if not path:
        return None
    if _drive_root_pattern.fullmatch(path):
        return ""
    parent = path.rsplit("\\", 1)[0]
    return parent + "\\" if len(parent) == 2 and parent[1] == ":" else parent


def _entry_result(path: str, entries: list[dict[str, Any]], parent: str | None) -> dict[str, Any]:
    entries.sort(key=lambda entry: (not entry["is_dir"], entry["name"].casefold()))
    total_count = len(entries)
    limited = entries[:max_entries]
    result_entries = []
    for entry in limited:
        entry_path = entry.get("path") or (
            f"{path}{entry['name']}"
            if _drive_root_pattern.fullmatch(path)
            else f"{path}\\{entry['name']}"
        )
        result_entries.append({**entry, "path": entry_path})
    return {
        "path": path,
        "parent": parent,
        "entries": result_entries,
        "total_count": total_count,
        "truncated": total_count > max_entries,
    }


def _drive_entries() -> list[dict[str, Any]]:
    entries = []
    for drive in _list_drives():
        entry = {
            "name": drive[:2],
            "path": f"{drive[:2]}\\",
            "is_dir": True,
            "size": None,
            "modified_at": None,
            "ext": "",
        }
        try:
            unc = _mapped_unc(drive[:2])
        except Exception:
            unc = None
        if unc is not None:
            entry["unc"] = unc
        entries.append(entry)
    entries.sort(key=lambda entry: entry["name"].casefold())
    return entries


def _list_entries(path: str, include_files: bool) -> list[dict[str, Any]]:
    """Return child entry metadata, skipping entries that cannot be read."""
    entries = []
    with os.scandir(_native_path(path)) as scanned:
        for entry in scanned:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                if not is_dir and not include_files:
                    continue
                stat = entry.stat(follow_symlinks=False)
                modified_at = datetime.fromtimestamp(stat.st_mtime, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            except OSError:
                continue
            entries.append(
                {
                    "name": entry.name,
                    "is_dir": is_dir,
                    "size": None if is_dir else stat.st_size,
                    "modified_at": modified_at,
                    "ext": "" if is_dir else os.path.splitext(entry.name)[1].lower(),
                }
            )
    return entries


def check_folder(path: str) -> None:
    """Return when an absolute folder can be read; otherwise raise its OS error."""
    path = path.strip()
    if not path.startswith("\\\\") and not path.startswith("/"):
        raise FileNotFoundError(path)
    with os.scandir(path) as entries:
        next(entries, None)


def list_local(path: str, include_files: bool) -> dict[str, Any]:
    """List a local drive or directory using the Windows worker path format."""
    normalized_path = _normalize_path(path)
    if not normalized_path:
        return _entry_result("", _drive_entries(), None)
    return _entry_result(
        normalized_path,
        _list_entries(normalized_path, include_files),
        _parent_path(normalized_path),
    )


def error_kind(error: BaseException) -> str:
    """Map local listing failures to the worker protocol error kinds."""
    if isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return "not_found"
    if isinstance(error, PermissionError):
        return "no_access"
    return "unreadable"
