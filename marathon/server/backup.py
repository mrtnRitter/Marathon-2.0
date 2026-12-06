"""Create encrypted server backups and run them on a background schedule."""

# IMPORTS
import json
import logging
import os
import shutil
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone, tzinfo
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from marathon.backup_archive import BackupStopped, write_backup
from marathon.common.version import app_version
from marathon.server.backup_settings import auto_status, get_backup_settings, read_backup_password
from marathon.server.config import root_dir
from marathon.server.db.dump import DumpCancelled, export_database
from marathon.server.schedule import ScheduleError, next_occurrence


# CONFIG
app_name = "Marathon backup"
_logger = logging.getLogger("marathon.backup")
_size_units = ("B", "KB", "MB", "GB", "TB")
_backup_chunk_size = 1048576


# FUNC
def _utc_text(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("Backup-Zeit braucht eine Zeitzone")
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _remove_path(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
        return
    shutil.rmtree(path)


def _has_symlink_component(root: Path, path: Path) -> bool:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return True
    current = root
    if current.is_symlink():
        return True
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _regular_file(path: Path, root: Path | None = None) -> bool:
    if root is not None and _has_symlink_component(root, path):
        return False
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _iter_source_files(root: Path, relative_directory: str, archive_prefix: str):
    source_dir = root / relative_directory
    if _has_symlink_component(root, source_dir):
        return
    try:
        if not stat.S_ISDIR(source_dir.lstat().st_mode):
            return
    except OSError:
        return

    def raise_walk_error(error: OSError) -> None:
        raise error

    for current, directories, filenames in os.walk(source_dir, topdown=True, followlinks=False, onerror=raise_walk_error):
        current_path = Path(current)
        directories[:] = sorted(name for name in directories if not (current_path / name).is_symlink())
        for filename in sorted(filenames):
            path = current_path / filename
            if not _regular_file(path, root):
                continue
            relative = path.relative_to(source_dir).as_posix()
            yield f"{archive_prefix}/{relative}", path


def _source_entries(root: Path, role: str, prod_root_ca_file: str) -> tuple[list[tuple[str, Path]], str | None]:
    entries: list[tuple[str, Path]] = []
    files = (
        ("config/marathon.local.toml", "files/local.toml"),
        (".data/smtp.pass", "files/smtp.pass"),
    )
    for source, archive_name in files:
        path = root / source
        if _regular_file(path, root):
            entries.append((archive_name, path))

    entries.extend(_iter_source_files(root, ".cert/caddy", "files/cert/caddy"))
    entries.extend(_iter_source_files(root, ".data/client", "files/client"))

    if role != "dev":
        return sorted(entries, key=lambda item: item[0]), None

    signing_key = root / ".data/signing/package_ed25519.pem"
    if _regular_file(signing_key, root):
        entries.append(("files/signing/package_ed25519.pem", signing_key))

    prod_root_ca: str | None = None
    if prod_root_ca_file:
        candidate = Path(prod_root_ca_file)
        if not candidate.is_absolute():
            candidate = root / candidate
        if not _has_symlink_component(root, candidate) and _regular_file(candidate, root):
            try:
                resolved_root = root.resolve()
                resolved_file = candidate.resolve(strict=True)
                relative = resolved_file.relative_to(resolved_root)
            except (OSError, ValueError):
                pass
            else:
                entries.append(("files/prod-root.crt", candidate))
                prod_root_ca = relative.as_posix()

    return sorted(entries, key=lambda item: item[0]), prod_root_ca


def _settings_bytes(engine: Engine) -> bytes:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT key, value FROM settings ORDER BY key")).mappings().all()
    settings = {row["key"]: row["value"] for row in rows}
    return json.dumps(settings, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _save_last_result(directory: Path, result: dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, prefix=".state.json.", suffix=".tmp", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump({"last_result": result}, temporary_file, ensure_ascii=False, separators=(",", ":"))
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, directory / "state.json")
    except BaseException:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _failure_result(trigger: str, started_at: str, message: str) -> dict[str, Any]:
    return {
        "trigger": trigger,
        "ok": False,
        "message": message,
        "file": None,
        "size": None,
        "started_at": started_at,
        "finished_at": _utc_text(_utc_now()),
    }


def backup_file_name(role: str, created_at: datetime, trigger: str) -> str:
    """Return the canonical UTC filename for a server backup."""
    stamp = _utc_text(created_at).replace("-", "").replace(":", "")
    return f"marathon-backup-{role}-{stamp}-{trigger}.mbak"


def format_size(size: int) -> str:
    """Format a byte count with binary units and at most one decimal place."""
    if size < 0:
        return str(size)
    value = Decimal(size)
    unit_index = 0
    while value >= 1024 and unit_index < len(_size_units) - 1:
        value /= 1024
        unit_index += 1
    if unit_index == 0:
        number = str(int(value))
    else:
        rounded = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        number = format(rounded, "f").rstrip("0").rstrip(".").replace(".", ",")
    return f"{number} {_size_units[unit_index]}"


def read_last_result(directory: Path) -> dict[str, Any] | None:
    """Read the last completed backup result, if a valid state file exists."""
    try:
        state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    result = state.get("last_result") if isinstance(state, dict) else None
    return result if isinstance(result, dict) else None


def run_backup(
    engine: Engine,
    *,
    settings: Mapping[str, Any],
    password: str,
    role: str,
    trigger: str,
    now: datetime,
    should_stop: Callable[[], bool],
    root: Path,
    directory: Path,
    prod_root_ca_file: str = "",
    export_timeout_s: float = 1800.0,
) -> dict[str, Any]:
    """Export, encrypt, retain, and persist one backup run result."""
    root = Path(root).resolve()
    directory = Path(directory)
    configured_path = settings.get("path")
    backup_directory = Path(configured_path) if isinstance(configured_path, str) and configured_path.strip() else None
    started_at = _utc_text(now)
    filename = backup_file_name(role, now, trigger)
    final_path = backup_directory / filename if backup_directory is not None else None
    part_path = backup_directory / f"{filename}.part" if backup_directory is not None else None
    work_dir = directory / "work"
    timed_out = False
    ok = False
    result_file: str | None = None
    size: int | None = None
    message = ""

    def export_should_stop() -> bool:
        nonlocal timed_out
        if should_stop():
            return True
        if time.monotonic() - export_started >= export_timeout_s:
            timed_out = True
            return True
        return False

    try:
        directory.mkdir(parents=True, exist_ok=True)
        if backup_directory is None:
            raise ValueError("kein Backup-Ordner eingetragen")
        backup_directory.mkdir(parents=True, exist_ok=True)
        for stale_part in backup_directory.glob(f"marathon-backup-{role}-*.mbak.part"):
            stale_part.unlink()
        _remove_path(work_dir)
        work_dir.mkdir(parents=True)
        dump_path = work_dir / "db.dump"
        export_started = time.monotonic()
        try:
            dump_manifest = export_database(engine, dump_path, export_should_stop)
        except (BackupStopped, DumpCancelled):
            if timed_out:
                raise TimeoutError(f"Datenbank-Export nach {int(export_timeout_s)} s abgebrochen")
            raise
        if timed_out:
            raise TimeoutError(f"Datenbank-Export nach {int(export_timeout_s)} s abgebrochen")
        if should_stop():
            raise BackupStopped("Backup processing stopped")

        entries: list[tuple[str, Path | bytes]] = [("db.dump", dump_path), ("settings.json", _settings_bytes(engine))]
        file_entries, prod_root_ca = _source_entries(root, role, prod_root_ca_file)
        entries.extend(file_entries)
        entries.sort(key=lambda item: item[0])
        manifest = {
            "version": app_version,
            "schema": dump_manifest["revision"],
            "role": role,
            "created_at": started_at,
            "trigger": trigger,
            "prod_root_ca": prod_root_ca,
        }
        header = {"version": app_version, "role": role, "created_at": started_at, "trigger": trigger}
        with part_path.open("xb") as target:
            write_backup(
                target,
                password,
                header,
                manifest,
                entries,
                should_stop=should_stop,
                chunk_size=_backup_chunk_size,
            )
        if should_stop():
            raise BackupStopped("Backup processing stopped")
        os.replace(part_path, final_path)
        size = final_path.stat().st_size
        result_file = filename
        ok = True
        message = f"Backup erstellt: {filename} ({format_size(size)})"
        try:
            keep = settings.get("keep", 14)
            automatic = sorted(
                (
                    path for path in backup_directory.glob(f"marathon-backup-{role}-*-auto.mbak")
                    if not path.is_symlink() and path.is_file()
                ),
                key=lambda path: path.name,
            )
            for old_path in automatic[: max(0, len(automatic) - keep)]:
                old_path.unlink()
        except Exception as error:
            message += f" – alte Backups nicht gelöscht: {str(error) or type(error).__name__}"
    except (BackupStopped, DumpCancelled):
        message = "Backup fehlgeschlagen: abgebrochen"
    except TimeoutError as error:
        message = f"Backup fehlgeschlagen: {error}"
    except Exception as error:
        if should_stop():
            message = "Backup fehlgeschlagen: abgebrochen"
        else:
            message = f"Backup fehlgeschlagen: {str(error) or type(error).__name__}"
    finally:
        if part_path is not None:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            _remove_path(work_dir)
        except OSError:
            pass

    result = {
        "trigger": trigger,
        "ok": ok,
        "message": message,
        "file": result_file,
        "size": size,
        "started_at": started_at,
        "finished_at": _utc_text(_utc_now()),
    }
    _save_last_result(directory, result)
    return result


# EXCEPTIONS
class BackupConflict(Exception):
    """A manual backup request conflicts with current backup or restore activity."""


# FUNC
class BackupRunner:
    """Run automatic and requested backups on one stoppable daemon thread."""

    def __init__(
        self,
        engine_provider: Callable[[], Engine],
        role: str,
        *,
        root: Path = root_dir,
        directory: Path | None = None,
        password_file: Path | None = None,
        prod_root_ca_file: str = "",
        clock: Callable[[], datetime] = _utc_now,
        tz: tzinfo | None = None,
        run: Callable[..., dict[str, Any]] = run_backup,
    ) -> None:
        """Configure a backup runner without starting its background thread."""
        self._engine_provider = engine_provider
        self._role = role
        self._root = Path(root)
        self._directory = Path(directory) if directory is not None else self._root / ".data" / "backup"
        self._password_file = Path(password_file) if password_file is not None else self._root / ".data" / "backup.pass"
        self._prod_root_ca_file = prod_root_ca_file
        self._clock = clock
        self._tz = tz
        self._run_function = run
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._thread: threading.Thread | None = None
        self._started = False
        self._stop_event = threading.Event()
        self._settings: dict[str, Any] | None = None
        self._password = ""
        self._running: dict[str, str] | None = None
        self._running_started: datetime | None = None
        self._manual_pending = False
        self._manual_settings: dict[str, Any] | None = None
        self._manual_password = ""
        self._restore_reserved = False
        self._next_run_at: datetime | None = None
        self._recalculate = True
        self._recalculate_after: datetime | None = None
        self._last_result = read_last_result(self._directory)

    def start(self) -> None:
        """Start the daemon thread once; a stopped runner cannot be restarted."""
        with self._condition:
            if self._started or self._stop_event.is_set():
                return
            self._started = True
            self._thread = threading.Thread(target=self._run, name="marathon-backup", daemon=True)
            self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> bool:
        """Request shutdown and wait no longer than the requested timeout."""
        self._stop_event.set()
        with self._condition:
            thread = self._thread
            self._condition.notify_all()
        if thread is None:
            with self._condition:
                if self._running is None:
                    return True
        elif not thread.is_alive():
            return True
        elif thread is threading.current_thread():
            return False
        else:
            thread.join(max(0.0, timeout_s))
            if not thread.is_alive():
                return True

        with self._condition:
            running = dict(self._running) if self._running is not None else None
        if running is not None:
            result = {
                "trigger": running["trigger"],
                "ok": False,
                "message": "Backup fehlgeschlagen: abgebrochen",
                "file": None,
                "size": None,
                "started_at": running["started_at"],
                "finished_at": _utc_text(self._clock()),
            }
            _save_last_result(self._directory, result)
            latest_result = None
            with self._condition:
                if self._running == running:
                    self._last_result = result
                    self._running = None
                    self._running_started = None
                    self._manual_pending = False
                    self._manual_settings = None
                    self._manual_password = ""
                else:
                    latest_result = self._last_result
            if latest_result is not None and latest_result != result:
                _save_last_result(self._directory, latest_result)
        return thread is None

    def notify_settings_changed(self) -> None:
        """Wake the runner to reload settings and recompute its next occurrence."""
        with self._condition:
            self._recalculate = True
            self._recalculate_after = None
            self._condition.notify_all()

    def request_run(self) -> None:
        """Request one manual backup or raise the matching HTTP 409 conflict."""
        with self._engine_provider().connect() as connection:
            settings = get_backup_settings(connection)
        password = read_backup_password(self._password_file)
        with self._condition:
            if not isinstance(settings.get("path"), str) or not settings.get("path", "").strip():
                raise BackupConflict("Kein Backup-Ordner eingetragen")
            if not password:
                raise BackupConflict("Kein Backup-Passwort gesetzt")
            if self._running is not None:
                raise BackupConflict("Ein Backup läuft bereits")
            if self._restore_reserved:
                raise BackupConflict("Ein Backup wird gerade eingespielt")
            if self._stop_event.is_set():
                raise BackupConflict("Backup-Dienst wurde beendet")
            now = self._clock()
            self._running = {"trigger": "manual", "started_at": _utc_text(now)}
            self._running_started = now
            self._manual_pending = True
            self._manual_settings = dict(settings)
            self._manual_password = password
            self._condition.notify_all()

    def reserve_restore(self) -> bool:
        """Reserve backup activity for restore unless a backup is running."""
        with self._condition:
            if self._running is not None:
                return False
            self._restore_reserved = True
            return True

    def release_restore(self) -> None:
        """Release a previously acquired restore reservation."""
        with self._condition:
            self._restore_reserved = False
            self._condition.notify_all()

    def status(self) -> dict[str, Any]:
        """Return the latest in-memory schedule, running, and result state."""
        with self._lock:
            return {
                "next_run_at": _utc_text(self._next_run_at) if self._next_run_at is not None else None,
                "running": dict(self._running) if self._running is not None else None,
                "last_result": dict(self._last_result) if self._last_result is not None else None,
            }

    def _refresh_configuration(self) -> None:
        try:
            with self._engine_provider().connect() as connection:
                settings = get_backup_settings(connection)
        except Exception as error:
            _logger.warning("Backup-Einstellungen konnten nicht gelesen werden: %s", type(error).__name__)
            settings = None
        try:
            password = read_backup_password(self._password_file)
        except OSError as error:
            _logger.warning("Backup-Passwort konnte nicht gelesen werden: %s", type(error).__name__)
            password = ""
        with self._condition:
            if settings is not None:
                self._settings = settings
            self._password = password
            self._condition.notify_all()

    def _set_next_run_locked(self, after: datetime) -> None:
        settings = self._settings or {}
        if not auto_status(settings, bool(self._password))["active"]:
            self._next_run_at = None
            return
        try:
            start_value = settings.get("start")
            start = start_value if isinstance(start_value, datetime) else datetime.fromisoformat(str(start_value).replace("Z", "+00:00"))
            self._next_run_at = next_occurrence(
                start, settings["every"], settings["unit"], after=after, tz=self._tz
            )
        except (ScheduleError, TypeError, ValueError) as error:
            _logger.warning("Backup-Zeitplan konnte nicht berechnet werden: %s", type(error).__name__)
            self._next_run_at = None

    def _wait_seconds_locked(self, now: datetime) -> float:
        if self._next_run_at is None:
            return 60.0
        remaining = (self._next_run_at - now.astimezone(timezone.utc)).total_seconds()
        return max(0.0, min(60.0, remaining))

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self._refresh_configuration()
            run_request: tuple[str, datetime, dict[str, Any], str] | None = None
            with self._condition:
                if self._stop_event.is_set():
                    break
                now = self._clock()
                if self._recalculate:
                    after = self._recalculate_after or now
                    self._set_next_run_locked(after)
                    self._recalculate = False
                    self._recalculate_after = None
                if self._manual_pending:
                    started = self._running_started or now
                    settings = self._manual_settings or {}
                    password = self._manual_password
                    self._manual_pending = False
                    self._manual_settings = None
                    run_request = ("manual", started, settings, password)
                elif self._next_run_at is not None and now.astimezone(timezone.utc) >= self._next_run_at:
                    if self._restore_reserved:
                        self._set_next_run_locked(now)
                    else:
                        started = now
                        self._running = {"trigger": "auto", "started_at": _utc_text(started)}
                        self._running_started = started
                        run_request = ("auto", started, dict(self._settings or {}), self._password)
                if run_request is None:
                    self._condition.wait(self._wait_seconds_locked(now))
                    continue
            self._execute_run(*run_request)

        with self._condition:
            if self._manual_pending:
                self._manual_pending = False
                self._running = None
                self._running_started = None
            self._condition.notify_all()

    def _execute_run(self, trigger: str, started: datetime, settings: dict[str, Any], password: str) -> None:
        started_text = _utc_text(started)
        persist_result = False
        try:
            result = self._run_function(
                self._engine_provider(),
                settings=settings,
                password=password,
                role=self._role,
                trigger=trigger,
                now=started,
                should_stop=self._stop_event.is_set,
                root=self._root,
                directory=self._directory,
                prod_root_ca_file=self._prod_root_ca_file,
            )
            if not isinstance(result, dict):
                raise TypeError("Backup-Lauf lieferte kein Ergebnis")
        except Exception as error:
            _logger.warning("Backup-Lauf fehlgeschlagen (%s)", type(error).__name__)
            result = _failure_result(trigger, started_text, f"Backup fehlgeschlagen: {str(error) or type(error).__name__}")
            persist_result = True
        finished = self._clock()
        with self._condition:
            expected_running = {"trigger": trigger, "started_at": started_text}
            if self._running != expected_running:
                return
            self._last_result = result
            self._running = None
            self._running_started = None
            self._recalculate = True
            self._recalculate_after = finished
            self._condition.notify_all()
        if persist_result:
            try:
                _save_last_result(self._directory, result)
            except OSError as state_error:
                _logger.warning("Backup-Status konnte nicht gespeichert werden: %s", type(state_error).__name__)


# MAIN
def main() -> None:
    """Keep this service module inert when run directly."""
    return None


# EXEC
if __name__ == "__main__":
    main()
