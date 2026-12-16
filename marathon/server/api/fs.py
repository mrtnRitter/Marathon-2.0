"""Server-side file-server entries API."""

# IMPORTS
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timezone
import os
import re
import sys
from threading import Event
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.engine import Engine

from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed, ensure_login
from marathon.common.share_mount import ShareMountUnavailable, list_shares
from marathon.modules.watchfolder.rules import validate_path
from marathon.server.api.deps import get_engine
from marathon.server.db.settings_writes import get_file_servers, get_share_credentials
from marathon.server.share_access import server_share_path


# CONFIG
router = APIRouter(tags=["fs"])
list_timeout_s = 10.0
max_entries = 10000
os_name = "nt" if os.name == "nt" else sys.platform
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="marathon-fs")
_invalid_server_path = "Nur Freigaben der eingetragenen Dateiserver"
_non_windows_server = "Freigaben lassen sich nur auf einem Windows- oder Linux-Server anzeigen"
_unc_path_pattern = re.compile(r"^\\\\([^\\]+)(?:\\([^\\]+(?:\\[^\\]+)*))?$")


# FUNC
def _native_path(path: str) -> str:
    """Return a native path, allowing tests to map UNC paths to local folders."""
    return path


def _parse_unc_path(path: str) -> tuple[str, list[str]] | None:
    """Return the server address and path components for a valid UNC path."""
    match = _unc_path_pattern.fullmatch(path)
    if match is None:
        return None
    address, remainder = match.groups()
    return address, remainder.split("\\") if remainder else []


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


def _visible_shares(entries: Iterable[tuple[str, int]], host: str) -> list[dict[str, str]]:
    """Return sorted disk shares, excluding special shares."""
    shares = [
        {"name": name, "path": f"\\\\{host}\\{name}"}
        for name, share_type in entries
        if share_type & 0xFF == 0 and not share_type & 0x80000000
    ]
    shares.sort(key=lambda item: item["name"].casefold())
    return shares


def _list_shares(host: str) -> tuple[list[dict[str, str]], bool]:
    """Return remote disk shares and whether the result exceeds the response limit."""
    if os_name != "nt":
        raise OSError("NetShareEnum requires Windows")

    import ctypes
    from ctypes import wintypes

    class SHARE_INFO_1(ctypes.Structure):
        _fields_ = [
            ("shi1_netname", wintypes.LPWSTR),
            ("shi1_type", wintypes.DWORD),
            ("shi1_remark", wintypes.LPWSTR),
        ]

    netapi32 = ctypes.WinDLL("Netapi32", use_last_error=True)
    net_share_enum = netapi32.NetShareEnum
    net_share_enum.argtypes = [
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    net_share_enum.restype = wintypes.DWORD
    net_api_buffer_free = netapi32.NetApiBufferFree
    net_api_buffer_free.argtypes = [ctypes.c_void_p]
    net_api_buffer_free.restype = wintypes.DWORD

    entries: list[tuple[str, int]] = []
    resume_handle = wintypes.DWORD(0)
    while True:
        buffer = ctypes.c_void_p()
        entries_read = wintypes.DWORD(0)
        total_entries = wintypes.DWORD(0)
        previous_resume_handle = resume_handle.value
        status = net_share_enum(
            f"\\\\{host}",
            1,
            ctypes.byref(buffer),
            0xFFFFFFFF,
            ctypes.byref(entries_read),
            ctypes.byref(total_entries),
            ctypes.byref(resume_handle),
        )
        try:
            if status not in (0, 234):
                if status == 5:
                    raise PermissionError(status, f"Access denied: \\\\{host}")
                if status in (53, 67, 2250):
                    raise FileNotFoundError(status, f"Computer not found: \\\\{host}")
                raise OSError(status, f"NetShareEnum failed: \\\\{host}")
            if buffer.value:
                shares = ctypes.cast(buffer, ctypes.POINTER(SHARE_INFO_1))
                entries.extend(
                    (shares[index].shi1_netname, shares[index].shi1_type)
                    for index in range(entries_read.value)
                )
        finally:
            if buffer.value:
                net_api_buffer_free(buffer)
        if status == 234 and resume_handle.value == previous_resume_handle:
            raise OSError(status, f"NetShareEnum did not advance: \\\\{host}")
        if status != 234:
            break

    shares = _visible_shares(entries, host)
    return shares, len(shares) > max_entries


def list_host_shares(host: str) -> tuple[list[dict[str, str]], bool]:
    """Return visible disk shares for a remote host and whether they exceed the response limit."""
    return _list_shares(host)


def _cancel_future(future: Future[Any] | None) -> None:
    """Cancel work that has not started after the request deadline expires."""
    if future is not None:
        future.cancel()


def _list_mounted_entries(engine: Engine, path: str, include_files: bool, stop: Event) -> list[dict[str, Any]]:
    local_path = server_share_path(engine, path, timeout_s=list_timeout_s, stop=stop)
    if stop.is_set():
        return []
    return _list_entries(local_path, include_files)


def _share_access_error(error: ShareLoginDenied | ShareLoginFailed, path: str, *, folder: bool) -> HTTPException:
    if isinstance(error, ShareLoginDenied) or (
        isinstance(error, ShareMountUnavailable) and str(error) == "Einhängen nicht möglich: Zugangsdaten fehlen"
    ):
        return HTTPException(status_code=403, detail=f"Kein Zugriff auf {path}")
    if isinstance(error, ShareLoginFailed) and error.error_number in {995, 1460}:
        prefix = "Ordner antwortet nicht" if folder else "Rechner antwortet nicht"
        return HTTPException(status_code=504, detail=f"{prefix}: {path}")
    prefix = "Ordner nicht lesbar" if folder else "Freigaben nicht lesbar"
    return HTTPException(status_code=502, detail=f"{prefix}: {path}")


def _entry_result(path: str, entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Sort and cap file-system entries while preserving their full count."""
    entries.sort(key=lambda entry: (not entry["is_dir"], entry["name"].casefold()))
    total_count = len(entries)
    limited = entries[:max_entries]
    return {
        "path": path,
        "parent": None,
        "entries": [
            {
                **entry,
                "path": f"{path}\\{entry['name']}",
            }
            for entry in limited
        ],
        "total_count": total_count,
        "truncated": total_count > max_entries,
    }


# ROUTES
@router.get("/fs/entries")
def get_entries(
    path: str,
    include_files: bool = True,
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """List shares or entries below a registered file server."""
    normalized_path = path.strip().replace("/", "\\").rstrip("\\")
    parsed_path = _parse_unc_path(normalized_path)
    if parsed_path is None:
        raise HTTPException(status_code=422, detail=_invalid_server_path)

    host, components = parsed_path
    with engine.connect() as connection:
        servers = get_file_servers(connection)
        credentials = get_share_credentials(connection) if os_name == "nt" or not components else {}
    if host.casefold() not in {server["address"].casefold() for server in servers}:
        raise HTTPException(status_code=422, detail=_invalid_server_path)
    if any(component.rstrip(" .") in {"", ".", ".."} for component in components):
        raise HTTPException(status_code=422, detail=_invalid_server_path)
    if os_name not in {"nt", "linux"}:
        raise HTTPException(status_code=422, detail=_non_windows_server)

    credential = credentials.get(host.casefold())
    if os_name == "nt" and credential is not None:
        try:
            ensure_login(host, credential["username"], credential["password"])
        except (ShareLoginDenied, ShareLoginFailed) as error:
            raise _share_access_error(error, normalized_path, folder=bool(components)) from error

    stop = Event()
    if components:
        validation_error = validate_path(normalized_path)
        if validation_error:
            raise HTTPException(status_code=422, detail=validation_error)
        parent = f"\\\\{host}" if len(components) == 1 else normalized_path.rsplit("\\", 1)[0]
        future: Future[list[dict[str, Any]]] | None = None
        try:
            if os_name == "linux":
                future = _executor.submit(_list_mounted_entries, engine, normalized_path, include_files, stop)
            else:
                future = _executor.submit(_list_entries, normalized_path, include_files)
            entries = future.result(timeout=list_timeout_s)
        except FutureTimeout:
            stop.set()
            _cancel_future(future)
            raise HTTPException(
                status_code=504, detail=f"Ordner antwortet nicht: {normalized_path}"
            ) from None
        except (ShareLoginDenied, ShareLoginFailed) as error:
            raise _share_access_error(error, normalized_path, folder=True) from error
        except (FileNotFoundError, NotADirectoryError) as error:
            raise HTTPException(
                status_code=404, detail=f"Ordner nicht gefunden: {normalized_path}"
            ) from error
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=f"Kein Zugriff auf {normalized_path}") from error
        except OSError as error:
            raise HTTPException(
                status_code=502, detail=f"Ordner nicht lesbar: {normalized_path}"
            ) from error
        except Exception as error:
            raise HTTPException(
                status_code=502, detail=f"Ordner nicht lesbar: {normalized_path}"
            ) from error
        result = _entry_result(normalized_path, entries)
        result["parent"] = parent
        return result

    if os_name == "linux" and credential is None:
        raise HTTPException(status_code=403, detail=f"Kein Zugriff auf {normalized_path}")

    share_future: Future[list[str]] | Future[tuple[list[dict[str, str]], bool]] | None = None
    try:
        if os_name == "linux":
            share_future = _executor.submit(
                list_shares, host, credential["username"], credential["password"],
                timeout_s=list_timeout_s, stop=stop,
            )
            names = share_future.result(timeout=list_timeout_s)
        else:
            share_future = _executor.submit(_list_shares, host)
            shares, _ = share_future.result(timeout=list_timeout_s)
            names = [share["name"] for share in shares]
    except FutureTimeout:
        stop.set()
        _cancel_future(share_future)
        raise HTTPException(status_code=504, detail=f"Rechner antwortet nicht: {normalized_path}") from None
    except (ShareLoginDenied, ShareLoginFailed) as error:
        raise _share_access_error(error, normalized_path, folder=False) from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=f"Kein Zugriff auf {normalized_path}") from error
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=404, detail=f"Rechner nicht gefunden: {normalized_path}"
        ) from error
    except Exception as error:
        raise HTTPException(
            status_code=502, detail=f"Freigaben nicht lesbar: {normalized_path}"
        ) from error

    names.sort(key=str.casefold)
    share_entries = [
        {
            "name": name,
            "path": f"{normalized_path}\\{name}",
            "is_dir": True,
            "size": None,
            "modified_at": None,
            "ext": "",
        }
        for name in names
    ]
    total_count = len(share_entries)
    return {
        "path": normalized_path,
        "parent": None,
        "entries": share_entries[:max_entries],
        "total_count": total_count,
        "truncated": total_count > max_entries,
    }
