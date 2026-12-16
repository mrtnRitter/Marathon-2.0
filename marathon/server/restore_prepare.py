"""Validate and stage a Marathon backup before restarting for restore."""

# IMPORTS
import json
import logging
import os
import shutil
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from sqlalchemy import text
from sqlalchemy.engine import Engine

from marathon.backup_archive import BackupArchiveError, BackupStopped, check_password, extract_backup, read_header
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
from marathon.common.version import app_name, app_version
from marathon.packaging import _version_tuple
from marathon.server.backup import BackupRunner
from marathon.server.config import data_dir
from marathon.server.share_access import server_share_path
from marathon.server import updates
from marathon.updater import _atomic_json, _remove_path


# CONFIG
restore_exit_code = 77
restore_dir: Path = data_dir / "restore"
_logger = logging.getLogger("marathon.server")
_T = TypeVar("_T")


# EXCEPTIONS
class RestoreConflict(Exception):
    """A restore request conflicts with another server operation."""


class RestoreInputError(Exception):
    """A restore request or its backup archive is invalid."""


class _ReadTimeout(Exception):
    """A bounded backup-file operation did not finish in time."""


# FUNC
def _utc_text(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _has_newer_restore_result(directory: Path, state: dict[str, Any]) -> bool:
    result_path = directory / "result.json"
    result = _read_json(result_path)
    requested_at = state.get("requested_at")
    finished_at = result.get("finished_at") if result is not None else None
    if not isinstance(requested_at, str) or not isinstance(finished_at, str):
        return False
    if finished_at != requested_at:
        return finished_at > requested_at
    try:
        return result_path.stat().st_mtime_ns > (directory / "state.json").stat().st_mtime_ns
    except OSError:
        return False


def _run_bounded(function: Callable[[], _T], deadline: float, stop: threading.Event) -> _T:
    if deadline <= time.monotonic():
        stop.set()
        raise _ReadTimeout
    result: list[_T] = []
    errors: list[Exception] = []

    def run() -> None:
        try:
            result.append(function())
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=run, name="marathon-restore-read", daemon=True)
    thread.start()
    thread.join(max(0.0, deadline - time.monotonic()))
    if thread.is_alive():
        stop.set()
        raise _ReadTimeout
    if errors:
        raise errors[0]
    return result[0]


def _archive_call(path: Path, function: Callable[..., _T], *args: Any) -> _T:
    with path.open("rb") as stream:
        return function(stream, *args)


def _role_name(role: str) -> str:
    return "Dev" if role.casefold() == "dev" else "Prod"


def _check_role(backup_role: str, server_role: str) -> None:
    if backup_role.casefold() != server_role.casefold():
        raise RestoreInputError(
            f"Backup stammt von einem {_role_name(backup_role)}-Server, "
            f"dieser Server ist {_role_name(server_role)}"
        )


def _check_version(version: str, installed_version: str) -> None:
    if _version_tuple(version) > _version_tuple(installed_version):
        raise RestoreInputError(
            f"Backup stammt aus Version {version} – zuerst ein Update auf {version} oder neuer einspielen"
        )


def _remove_if_present(path: Path) -> None:
    if path.exists() or path.is_symlink():
        _remove_path(path)


def _write_password(path: Path, password: str) -> None:
    path.write_bytes(password.encode("utf-8"))
    if os.name != "nt":
        path.chmod(0o600)


def _apply_settings(connection_engine: Engine, values: dict[str, Any]) -> None:
    with connection_engine.begin() as connection:
        connection.execute(text("DELETE FROM settings"))
        insert = text("INSERT INTO settings (key, value) VALUES (:key, CAST(:value AS jsonb))")
        for key, value in values.items():
            connection.execute(insert, {"key": key, "value": json.dumps(value, ensure_ascii=False, allow_nan=False)})


def recover_on_start(engine: Engine, directory: Path, now: datetime) -> None:
    """Recover an interrupted restore and apply staged settings before server startup."""
    directory = Path(directory)
    state_path = directory / "state.json"
    if state_path.exists():
        try:
            state = _read_json(state_path)
            if state is not None and _has_newer_restore_result(directory, state):
                _remove_if_present(directory / "staged")
            else:
                _atomic_json(directory / "result.json", {
                    "ok": False,
                    "message": "Einspielen wurde nicht ausgeführt",
                    "finished_at": _utc_text(now),
                })
                _remove_if_present(directory / "staged")
            state_path.unlink(missing_ok=True)
        except OSError as error:
            _logger.warning("Unterbrochenes Einspielen konnte nicht vollständig bereinigt werden: %s", error)

    settings_path = directory / "apply_settings.json"
    if not settings_path.exists():
        return
    try:
        values = json.loads(settings_path.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise ValueError("Einstellungen müssen ein JSON-Objekt sein")
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        _logger.warning("Wiederhergestellte Einstellungen sind ungültig: %s", error)
        try:
            settings_path.unlink(missing_ok=True)
        except OSError as remove_error:
            _logger.warning("Ungültige Einstellungsdatei konnte nicht entfernt werden: %s", remove_error)
        return

    try:
        _apply_settings(engine, values)
    except Exception as error:
        _logger.warning("Wiederhergestellte Einstellungen konnten nicht gespeichert werden: %s", error)
        return
    try:
        settings_path.unlink(missing_ok=True)
    except OSError as error:
        _logger.warning("Wiederhergestellte Einstellungsdatei konnte nicht entfernt werden: %s", error)


# MAIN
class RestorePreparer:
    """Validate backup restore requests and prepare their staged files."""

    def __init__(
        self,
        engine_provider: Callable[[], Engine],
        role: str,
        backup_runner: BackupRunner,
        request_exit: Callable[[], None],
        *,
        directory: Path | None = None,
        update_dir: Path | None = None,
        installed_version: str = app_version,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        read_timeout_s: float = 10.0,
    ) -> None:
        """Configure restore preparation without starting a worker thread."""
        self._engine_provider = engine_provider
        self._role = role
        self._backup_runner = backup_runner
        self._request_exit = request_exit
        self._directory = Path(directory) if directory is not None else restore_dir
        self._update_dir = Path(update_dir) if update_dir is not None else updates.update_dir
        self._installed_version = installed_version
        self._clock = clock
        self._read_timeout_s = read_timeout_s
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._restore: dict[str, str] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def _read_header(self, path: str, deadline: float, stop: threading.Event) -> tuple[Path, dict[str, Any]]:
        def resolve_and_read() -> tuple[Path, dict[str, Any]]:
            engine = self._engine_provider()
            remaining = deadline - time.monotonic()
            if remaining <= 0 or stop.is_set():
                stop.set()
                raise _ReadTimeout
            backup_path = Path(server_share_path(engine, path, timeout_s=remaining, stop=stop))
            if deadline <= time.monotonic() or stop.is_set():
                stop.set()
                raise _ReadTimeout
            return backup_path, _archive_call(backup_path, read_header)

        try:
            return _run_bounded(resolve_and_read, deadline, stop)
        except (_ReadTimeout, OSError, ShareLoginDenied, ShareLoginFailed):
            raise RestoreInputError(f"Backup-Datei nicht lesbar: {path}") from None
        except BackupArchiveError as error:
            raise RestoreInputError(str(error)) from error

    def check_file(self, path: str) -> dict[str, Any]:
        """Read a backup header and validate its role and version without changing state."""
        deadline = time.monotonic() + self._read_timeout_s
        _, header = self._read_header(path, deadline, threading.Event())
        _check_role(header["role"], self._role)
        _check_version(header["version"], self._installed_version)
        return {name: header[name] for name in ("encrypted", "role", "version", "created_at")}

    def start(
        self,
        *,
        path: str,
        password: str,
        restore_settings: bool,
        restore_data: bool,
        use_password: bool,
        requested_by: str,
    ) -> None:
        """Synchronously validate a request, then begin preparation in the background."""
        with self._start_lock:
            with self._lock:
                preparing = self._restore is not None
            if preparing or (self._directory / "state.json").exists():
                raise RestoreConflict("Ein Backup wird gerade eingespielt")
            if not self._backup_runner.reserve_restore():
                raise RestoreConflict("Ein Backup läuft gerade – bitte warten")

            try:
                if (self._update_dir / "state.json").exists():
                    raise RestoreConflict("Ein Update läuft gerade")
                if not restore_settings and not restore_data:
                    raise RestoreInputError("Bitte „Einstellungen“ oder „Daten“ wählen")

                read_deadline = time.monotonic() + self._read_timeout_s
                read_stop = threading.Event()
                backup_path, header = self._read_header(path, read_deadline, read_stop)

                _check_role(header["role"], self._role)
                _check_version(header["version"], self._installed_version)
                if header.get("encrypted", True):
                    try:
                        _run_bounded(
                            lambda: _archive_call(backup_path, check_password, password),
                            read_deadline,
                            read_stop,
                        )
                    except (_ReadTimeout, OSError):
                        raise RestoreInputError(f"Backup-Datei nicht lesbar: {path}") from None
                    except BackupArchiveError as error:
                        raise RestoreInputError("Passwort falsch oder Backup beschädigt") from error

                requested_at = _utc_text(self._clock())
                with self._lock:
                    self._restore = {"state": "preparing", "requested_at": requested_at}
                    self._stop_event = threading.Event()
                    thread = threading.Thread(
                        target=self._prepare,
                        args=(backup_path, path, password, restore_settings, restore_data,
                              use_password, requested_by, header, requested_at, self._stop_event),
                        name="marathon-restore-prepare",
                        daemon=True,
                    )
                    self._thread = thread
                thread.start()
            except Exception:
                self._backup_runner.release_restore()
                with self._lock:
                    self._restore = None
                    self._thread = None
                raise

    def _prepare(
        self,
        backup_path: Path,
        path_text: str,
        password: str,
        restore_settings: bool,
        restore_data: bool,
        use_password: bool,
        requested_by: str,
        header: dict[str, Any],
        requested_at: str,
        stop_event: threading.Event,
    ) -> None:
        staged_part = self._directory / "staged.part"
        staged = self._directory / "staged"
        state_path = self._directory / "state.json"
        state_attempted = False
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            _remove_if_present(staged_part)
            _remove_if_present(staged)
            with backup_path.open("rb") as stream:
                extracted_manifest = extract_backup(
                    stream, password, staged_part, should_stop=stop_event.is_set
                )
            _check_role(extracted_manifest["role"], self._role)
            _check_version(extracted_manifest["version"], self._installed_version)
            if stop_event.is_set():
                raise BackupStopped("Restore preparation stopped")
            staged_part.replace(staged)

            apply_settings_path = staged / "apply_settings.json"
            if restore_data and not restore_settings:
                with self._engine_provider().connect() as connection:
                    rows = connection.execute(text("SELECT key, value FROM settings ORDER BY key"))
                    values = {row.key: row.value for row in rows}
                _atomic_json(apply_settings_path, values)
            elif restore_settings and not restore_data:
                shutil.copyfile(staged / "settings.json", apply_settings_path)

            if use_password and header.get("encrypted", True):
                _write_password(staged / "backup.pass", password)

            state = {
                "state": "restarting",
                "restore_settings": restore_settings,
                "restore_data": restore_data,
                "backup_file": path_text,
                "backup_version": extracted_manifest["version"],
                "backup_created_at": extracted_manifest["created_at"],
                "requested_by": requested_by,
                "requested_at": requested_at,
            }
            if stop_event.is_set():
                raise BackupStopped("Restore preparation stopped")
            state_attempted = True
            _atomic_json(state_path, state)
            with self._lock:
                self._restore = None
            self._request_exit()
            return
        except BackupStopped:
            message = "Einspielen fehlgeschlagen: abgebrochen"
        except Exception as error:
            detail = str(error)
            if isinstance(error, OSError) and error.filename == str(backup_path):
                detail = detail.replace(repr(error.filename), repr(path_text))
            message = f"Einspielen fehlgeschlagen: {detail}"

        try:
            for cleanup_path in (staged_part, staged):
                try:
                    _remove_if_present(cleanup_path)
                except Exception as error:
                    _logger.warning("Restore-Datei konnte nicht entfernt werden: %s", error)
            if state_attempted:
                try:
                    state_path.unlink(missing_ok=True)
                except Exception as error:
                    _logger.warning("Restore-Status konnte nicht entfernt werden: %s", error)
            try:
                _atomic_json(self._directory / "result.json", {
                    "ok": False, "message": message, "finished_at": _utc_text(self._clock()),
                })
            except Exception as error:
                _logger.warning("Restore-Ergebnis konnte nicht geschrieben werden: %s", error)
        finally:
            try:
                self._backup_runner.release_restore()
            finally:
                with self._lock:
                    self._restore = None

    def status(self) -> dict[str, Any]:
        """Return current restore preparation and the last valid restore result."""
        with self._lock:
            preparing = dict(self._restore) if self._restore is not None else None
        restore = preparing
        if restore is None:
            state = _read_json(self._directory / "state.json")
            if state is not None and state.get("state") == "restarting" and isinstance(state.get("requested_at"), str):
                restore = {"state": "restarting", "requested_at": state["requested_at"]}
        result = _read_json(self._directory / "result.json")
        last_restore = None
        if (
            result is not None
            and type(result.get("ok")) is bool
            and isinstance(result.get("message"), str)
            and isinstance(result.get("finished_at"), str)
        ):
            last_restore = {name: result[name] for name in ("ok", "message", "finished_at")}
        return {"restore": restore, "last_restore": last_restore}

    def stop(self, timeout_s: float = 5.0) -> bool:
        """Request cancellation and wait no longer than timeout_s for preparation."""
        with self._lock:
            thread = self._thread
            self._stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout_s)
        return thread is None or not thread.is_alive()


# EXEC
