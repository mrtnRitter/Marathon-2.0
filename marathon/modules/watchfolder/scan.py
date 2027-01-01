"""List watchfolder files and plan changes to the known-file state."""

# IMPORTS
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
import threading

from marathon.common.folder_scan import (
    FileStat,
    FolderUnavailable,
    ScanStopped,
    WatchSettings,
    _active_listings,
    _active_listings_lock,
    _folder_error,
    _list_folder_sync,
    _list_folder_using,
)
from marathon.modules.watchfolder.rules import matches_extensions

# CONFIG

# FUNC


@dataclass(frozen=True)
class KnownFile:
    """Persisted observation of a watchfolder file."""

    size: int
    mtime_ns: int
    stable_since: datetime
    asset_id: str | None
    missing_since: datetime | None
    retention_purged: bool = False


@dataclass(frozen=True)
class ScanPlan:
    """Database changes and files ready for ingestion."""

    upserts: dict[str, KnownFile]
    deletes: tuple[str, ...]
    ready: tuple[str, ...]
    replaced: tuple[str, ...] = ()












def plan_scan(
    known: Mapping[str, KnownFile],
    listing: Mapping[str, FileStat],
    now: datetime,
    wait_s: float,
) -> ScanPlan:
    """Return the upserts, deletions, and newly stable files for a scan."""
    upserts: dict[str, KnownFile] = {}
    deletes = []
    ready = []
    replaced = []

    for path, stat in listing.items():
        previous = known.get(path)
        if previous is None:
            upserts[path] = KnownFile(stat.size, stat.mtime_ns, now, None, None)
        elif previous.retention_purged:
            if (previous.size, previous.mtime_ns) != (stat.size, stat.mtime_ns):
                upserts[path] = KnownFile(stat.size, stat.mtime_ns, now, None, None)
            elif previous.missing_since is not None:
                upserts[path] = KnownFile(
                    previous.size,
                    previous.mtime_ns,
                    previous.stable_since,
                    previous.asset_id,
                    None,
                    True,
                )
        elif previous.asset_id is None:
            if (previous.size, previous.mtime_ns) != (stat.size, stat.mtime_ns):
                upserts[path] = KnownFile(stat.size, stat.mtime_ns, now, None, None)
            elif (now - previous.stable_since).total_seconds() >= wait_s:
                ready.append(path)
        else:
            if (previous.size, previous.mtime_ns) != (stat.size, stat.mtime_ns):
                upserts[path] = KnownFile(stat.size, stat.mtime_ns, now, None, None)
                replaced.append(path)
            elif previous.missing_since is not None:
                upserts[path] = KnownFile(
                    previous.size,
                    previous.mtime_ns,
                    previous.stable_since,
                    previous.asset_id,
                    None,
                )

    for path, previous in known.items():
        if path in listing:
            continue
        if previous.retention_purged:
            if previous.missing_since is None:
                upserts[path] = KnownFile(
                    previous.size,
                    previous.mtime_ns,
                    previous.stable_since,
                    previous.asset_id,
                    now,
                    True,
                )
        elif previous.asset_id is None:
            deletes.append(path)
        elif previous.missing_since is None:
            upserts[path] = KnownFile(
                previous.size,
                previous.mtime_ns,
                previous.stable_since,
                previous.asset_id,
                now,
            )

    return ScanPlan(
        upserts,
        tuple(sorted(deletes)),
        tuple(sorted(ready)),
        tuple(sorted(replaced)),
    )


def _watchfolder_list_folder(
    settings: WatchSettings,
    timeout_s: float,
    stop: threading.Event | None = None,
) -> dict[str, FileStat]:
    """Delegate to common scanning while preserving the module patch point."""
    return _list_folder_using(settings, timeout_s, stop, _list_folder_sync)


list_folder = _watchfolder_list_folder
