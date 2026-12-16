"""Resolve paths for server-side access to configured SMB shares."""

# IMPORTS
from contextlib import suppress
import os
from pathlib import Path
import re
import sys
import threading

from sqlalchemy.engine import Engine

from marathon.common.share_login import ShareLoginFailed, ensure_login
from marathon.common.share_mount import (
    ShareMountUnavailable, ensure_mount, local_share_path, mount_root, release_mounts,
)
from marathon.common.worker_paths import share_root
from marathon.server.db.settings_writes import get_file_servers, get_share_credentials


# CONFIG
_os: str = "nt" if os.name == "nt" else sys.platform
_mountinfo_escape = re.compile(rb"\\([0-3][0-7]{2})")


# FUNC
def server_share_path(
    engine: Engine, path: str, timeout_s: float = 30, stop: threading.Event | None = None,
) -> str:
    """Log into a Windows share or map a Linux UNC path to its mounted location."""
    root = share_root(path)
    if root is None or _os not in {"nt", "linux"}:
        return path

    server, share = root[2:].split("\\")
    key = server.casefold()
    with engine.connect() as connection:
        registered = any(item["address"].casefold() == key for item in get_file_servers(connection))
        credential = get_share_credentials(connection).get(key) if registered else None

    if _os == "nt":
        if credential is not None:
            ensure_login(server, credential["username"], credential["password"], timeout_s=timeout_s, stop=stop)
        return path

    if not registered:
        raise ShareMountUnavailable(server, "Dateiserver nicht eingetragen")
    if credential is None:
        raise ShareMountUnavailable(server, "Zugangsdaten fehlen")

    parts = [part for part in path.strip()[2:].replace("/", "\\").split("\\") if part]
    if any(part in {".", ".."} for part in parts):
        raise ShareLoginFailed(server, 87)
    ensure_mount(server, share, credential["username"], credential["password"], timeout_s=timeout_s, stop=stop)
    return str(local_share_path(server, share).joinpath(*parts[2:]))


def release_server_mounts(address: str, mountinfo: Path = Path("/proc/self/mountinfo")) -> None:
    """Best-effort release of a Linux server's mounts across exact address spellings."""
    if _os != "linux":
        return

    names = {address: None}
    key = address.casefold()
    prefix = f"{mount_root}/"
    with suppress(OSError, ValueError):
        for entry in mountinfo.read_bytes().split(b"\n"):
            fields = entry.split(b" ", 5)
            if len(fields) < 5:
                continue
            mountpoint = _mountinfo_escape.sub(lambda match: bytes([int(match[1], 8)]), fields[4])
            path = os.fsdecode(mountpoint)
            if not path.startswith(prefix):
                continue
            server, sep, share = path[len(prefix):].partition("/")
            if server and sep and share and "/" not in share and server.casefold() == key:
                names[server] = None

    for name in names:
        with suppress(Exception):
            release_mounts(name)
