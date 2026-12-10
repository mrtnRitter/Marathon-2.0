"""Shared, standard-library-only folder scanning for watchfolders and workers."""

# IMPORTS
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
import os
import stat as stat_module
import threading
import time

# CONFIG
_active_listings: set[tuple[str, bool]] = set()
_active_listings_lock = threading.Lock()

# FUNC

@dataclass(frozen=True)
class WatchSettings:
    path: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    wait_s: float
    recursive: bool
    worker_id: str | None = None

@dataclass(frozen=True)
class FileStat:
    """File size and modification time from one listing."""

    size: int
    mtime_ns: int

class FolderUnavailable(Exception):
    """Raised when a watchfolder cannot be read or does not respond."""

class ScanStopped(Exception):
    """Raised when a caller stops waiting for a folder listing."""

def _matches_extensions(file_name: str, include: Sequence[str], exclude: Sequence[str]) -> bool:
    name = file_name.casefold()
    return (not include or any(name.endswith(extension) for extension in include)) and not any(
        name.endswith(extension) for extension in exclude
    )

def _folder_error(path: str, error: OSError, is_root: bool) -> FolderUnavailable:
    if is_root and isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return FolderUnavailable(f"Ordner nicht gefunden: {path}")
    if is_root and isinstance(error, PermissionError):
        return FolderUnavailable(f"Kein Zugriff auf {path}")
    return FolderUnavailable(f"Ordner nicht lesbar: {path} ({error})")

def iter_folder(settings: WatchSettings, stop: threading.Event | None = None) -> Iterator[tuple[str, FileStat]]:
    """Yield matching regular files without collecting a folder listing."""
    pending = [settings.path]
    while pending:
        if stop is not None and stop.is_set():
            raise ScanStopped()
        directory = pending.pop()
        is_root = directory == settings.path
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if stop is not None and stop.is_set():
                        raise ScanStopped()
                    try:
                        if entry.is_symlink():
                            continue
                        is_junction = getattr(entry, "is_junction", None)
                        if callable(is_junction) and is_junction():
                            continue
                        file_stat = entry.stat(follow_symlinks=False)
                        if os.name == "nt" and file_stat.st_file_attributes & getattr(
                            stat_module, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400
                        ):
                            continue
                        if stat_module.S_ISDIR(file_stat.st_mode):
                            if settings.recursive:
                                pending.append(entry.path)
                            continue
                        if (
                            stat_module.S_ISREG(file_stat.st_mode)
                            and _matches_extensions(entry.name, settings.include, settings.exclude)
                        ):
                            yield entry.path, FileStat(file_stat.st_size, file_stat.st_mtime_ns)
                    except OSError:
                        continue
                if stop is not None and stop.is_set():
                    raise ScanStopped()
        except ScanStopped:
            raise
        except OSError as error:
            if is_root:
                raise _folder_error(settings.path, error, True) from error


def _list_folder_sync(settings: WatchSettings) -> dict[str, FileStat]:
    listing: dict[str, FileStat] = {}

    def visit(directory: str, is_root: bool = False) -> None:
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        is_directory = entry.is_dir(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if is_directory:
                        if settings.recursive:
                            visit(os.path.join(directory, entry.name))
                        continue
                    if not _matches_extensions(entry.name, settings.include, settings.exclude):
                        continue
                    try:
                        file_stat = entry.stat()
                    except FileNotFoundError:
                        continue
                    if stat_module.S_ISREG(file_stat.st_mode):
                        listing[os.path.join(directory, entry.name)] = FileStat(file_stat.st_size, file_stat.st_mtime_ns)
        except FolderUnavailable:
            raise
        except OSError as error:
            raise _folder_error(settings.path, error, is_root) from error

    visit(settings.path, is_root=True)
    return listing

def _list_folder_using(
    settings: WatchSettings,
    timeout_s: float,
    stop: threading.Event | None,
    sync_listing: Callable[[WatchSettings], dict[str, FileStat]],
) -> dict[str, FileStat]:
    """List matching files, stopping promptly on cancellation or timeout."""
    path = settings.path
    key = (path, settings.recursive)
    if stop is not None and stop.is_set():
        raise ScanStopped()
    with _active_listings_lock:
        if stop is not None and stop.is_set():
            raise ScanStopped()
        if key in _active_listings:
            raise FolderUnavailable(f"Ordner antwortet nicht: {path} (vorherige Prüfung läuft noch)")
        _active_listings.add(key)

    completed = threading.Event()
    result: list[dict[str, FileStat] | BaseException] = []

    def run_listing() -> None:
        try:
            result.append(sync_listing(settings))
        except BaseException as error:
            result.append(error)
        finally:
            with _active_listings_lock:
                _active_listings.discard(key)
            completed.set()

    worker = threading.Thread(target=run_listing, name="watchfolder-listing", daemon=True)
    try:
        worker.start()
    except BaseException as error:
        with _active_listings_lock:
            _active_listings.discard(key)
        raise FolderUnavailable(f"Ordner nicht lesbar: {path} ({error})") from error

    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        if stop is not None and stop.is_set():
            raise ScanStopped()
        if completed.is_set():
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FolderUnavailable(f"Ordner antwortet nicht: {path}")
        completed.wait(min(0.2, remaining))

    outcome = result[0]
    if isinstance(outcome, BaseException):
        if isinstance(outcome, FolderUnavailable):
            raise outcome
        raise FolderUnavailable(f"Ordner nicht lesbar: {path} ({outcome})") from outcome
    return outcome


def list_folder(
    settings: WatchSettings,
    timeout_s: float,
    stop: threading.Event | None = None,
) -> dict[str, FileStat]:
    """List matching files through the shared scanner."""
    return _list_folder_using(settings, timeout_s, stop, _list_folder_sync)
