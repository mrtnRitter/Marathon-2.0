"""Stage and cancel signed server update packages."""

# IMPORTS
import json
import logging
import os
import shutil
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock, Thread, current_thread
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import Engine

from marathon.common.version import app_version
from marathon.packaging import check_compatibility, extract_package, verify_package
from marathon.server.config import data_dir


# CONFIG
update_dir = data_dir / "update"
update_exit_code = 76
_update_lock = Lock()
_logger = logging.getLogger("marathon.server")


# EXCEPTIONS
class UpdateConflict(Exception):
    """An update cannot be staged or cancelled in the current state."""


# FUNC
def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _remove_path(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _write_state(directory: Path, state: dict[str, Any]) -> None:
    state_path = directory / "state.json"
    temporary_path = directory / "state.json.tmp"
    try:
        temporary_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary_path, state_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _set_worker_status(engine: Engine, status: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET status = :status WHERE id = 'server-worker'"),
            {"status": status},
        )


def read_state(directory: Path) -> dict[str, Any] | None:
    """Read the pending update state, returning None when it is absent or unreadable."""
    return _read_json(Path(directory) / "state.json")


def read_result(directory: Path) -> dict[str, Any] | None:
    """Read the last update result, returning None when it is absent or unreadable."""
    return _read_json(Path(directory) / "result.json")


def update_status(directory: Path) -> dict[str, Any]:
    """Return the installed version, pending update, and last update result."""
    state = read_state(directory)
    result = read_result(directory)
    pending = None if state is None else {
        "version": state.get("version"),
        "state": state.get("state"),
        "requested_at": state.get("requested_at"),
    }
    last_result = None if result is None else {
        "version": result.get("version"),
        "ok": result.get("ok"),
        "message": result.get("message"),
        "finished_at": result.get("finished_at"),
    }
    return {"installed_version": app_version, "pending": pending, "last_result": last_result}


def stage_update(
    engine: Engine,
    package_path: Path,
    trusted_keys: Sequence[str],
    requested_by: str,
    directory: Path,
    now: datetime,
) -> dict[str, Any]:
    """Verify and stage one signed update, then drain the server worker."""
    directory = Path(directory)
    state_path = directory / "state.json"
    staged_dir = directory / "staged"
    with _update_lock:
        if state_path.exists():
            raise UpdateConflict("Ein Update läuft bereits")
        manifest = verify_package(package_path, trusted_keys)
        check_compatibility(manifest, app_version)
        directory.mkdir(parents=True, exist_ok=True)
        extract_package(package_path, manifest, staged_dir)
        try:
            timestamp = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
            timestamp = timestamp.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
            with engine.begin() as connection:
                server_worker_status = connection.execute(
                    text("SELECT status FROM workers WHERE id = 'server-worker'")
                ).scalar_one_or_none()
                state = {
                    "version": manifest["version"],
                    "state": "waiting",
                    "requested_by": requested_by,
                    "requested_at": timestamp,
                    "server_worker_status": server_worker_status,
                }
                _write_state(directory, state)
                if server_worker_status is not None and server_worker_status != "stopped":
                    connection.execute(
                        text("UPDATE workers SET status = 'draining' WHERE id = 'server-worker'")
                    )
        except Exception:
            state_path.unlink(missing_ok=True)
            _remove_path(staged_dir)
            raise
    return update_status(directory)


def cancel_update(engine: Engine, directory: Path) -> dict[str, Any]:
    """Cancel a waiting update and restore the server worker's previous status."""
    directory = Path(directory)
    state_path = directory / "state.json"
    staged_dir = directory / "staged"
    with _update_lock:
        state = read_state(directory)
        if state is None or state.get("state") != "waiting":
            if state is not None and state.get("state") == "installing":
                raise UpdateConflict("Update wird bereits installiert")
            raise UpdateConflict("Kein Update wartet")
        _remove_path(staged_dir)
        state_path.unlink(missing_ok=True)
        previous_status = state.get("server_worker_status")
        if previous_status is not None:
            _set_worker_status(engine, previous_status)
    return update_status(directory)


class UpdateWaiter:
    """Wait for server-worker jobs to finish before requesting a server update."""

    def __init__(
        self,
        engine_provider: Callable[[], Engine],
        directory: Path,
        request_update: Callable[[], None],
        interval_s: float = 1.0,
    ) -> None:
        if interval_s <= 0:
            raise ValueError("interval_s must be positive")
        self.engine_provider = engine_provider
        self.directory = Path(directory)
        self.request_update = request_update
        self.interval_s = interval_s
        self._stop_event = Event()
        self._thread: Thread | None = None
        self._start_lock = Lock()

    def start(self) -> None:
        """Start the daemon waiter once; repeated calls have no effect."""
        with self._start_lock:
            if self._thread is not None:
                return
            self._thread = Thread(target=self._run, name="UpdateWaiter", daemon=True)
            self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> bool:
        """Request an immediate stop and report whether the waiter has ended."""
        self._stop_event.set()
        with self._start_lock:
            thread = self._thread
        if thread is None:
            return True
        if thread is current_thread():
            return False
        thread.join(timeout_s)
        return not thread.is_alive()

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval_s):
            state = read_state(self.directory)
            if state is None or state.get("state") != "waiting":
                return
            try:
                with self.engine_provider().begin() as connection:
                    connection.execute(text("SET LOCAL lock_timeout = '2s'"))
                    connection.execute(text("SET LOCAL statement_timeout = '2s'"))
                    active_job = connection.execute(
                        text(
                            "SELECT 1 FROM jobs WHERE worker_id = 'server-worker' "
                            "AND status IN ('assigned', 'running', 'cancelling') LIMIT 1"
                        )
                    ).first() is not None
            except SQLAlchemyError as error:
                _logger.warning(
                    "Update-Wartedienst konnte Jobs nicht prüfen (%s)", type(error).__name__
                )
                continue
            if self._stop_event.is_set():
                return
            if active_job:
                continue
            with _update_lock:
                if self._stop_event.is_set():
                    return
                state = read_state(self.directory)
                if state is None or state.get("state") != "waiting":
                    return
                state["state"] = "installing"
                _write_state(self.directory, state)
            try:
                self.request_update()
            except Exception as error:
                _logger.warning("Update-Neustart konnte nicht angefordert werden (%s)", type(error).__name__)
            return


def _write_result(directory: Path, result: dict[str, Any]) -> None:
    result_path = directory / "result.json"
    temporary_path = directory / "result.json.tmp"
    try:
        temporary_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary_path, result_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _timestamp_utc(now: datetime) -> str:
    timestamp = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    return timestamp.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def recover_on_start(engine: Engine, directory: Path, now: datetime) -> None:
    """Recover an interrupted installation or apply the saved worker status once."""
    directory = Path(directory)
    state = read_state(directory)
    result = read_result(directory)
    if state is not None and state.get("state") == "installing":
        if (
            result is None
            or result.get("version") != state.get("version")
            or result.get("applied") is True
        ):
            server_worker_status = state.get("server_worker_status")
            if server_worker_status is not None:
                _set_worker_status(engine, server_worker_status)
            _write_result(
                directory,
                {
                    "version": state.get("version"),
                    "ok": False,
                    "message": f"Update auf {state.get('version')} wurde nicht installiert",
                    "finished_at": _timestamp_utc(now),
                    "server_worker_status": server_worker_status,
                    "applied": True,
                },
            )
            _remove_path(directory / "staged")
            (directory / "state.json").unlink(missing_ok=True)
            return
        _remove_path(directory / "staged")
        (directory / "state.json").unlink(missing_ok=True)

    if (
        result is None
        or result.get("server_worker_status") is None
        or result.get("applied") is True
    ):
        return
    _set_worker_status(engine, result["server_worker_status"])
    result["applied"] = True
    _write_result(directory, result)
