"""Backup settings and password storage."""

# IMPORTS
import os
import secrets
import tempfile
import threading
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, Engine

from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
from marathon.server.config import data_dir
from marathon.server.schedule import ScheduleError, normalize_interval
from marathon.server.share_access import server_share_path


# CONFIG
app_name = "Marathon backup settings"
app_version = "1.0.0"
backup_setting_key = "backup"
backup_password_file: Path = data_dir / "backup.pass"
_backup_dir_error = "Backup-Ordner: nur absoluter Pfad, z. B. \\\\server\\backup\\marathon"
_password_file_prefix = ".backup.pass."


# FUNC
def default_backup_settings() -> dict[str, Any]:
    """Return a fresh copy of the default backup settings."""
    return {"path": "", "every": None, "unit": None, "start": None, "keep": 14}


class BackupSettingsError(ValueError):
    """Raised when backup settings or a backup password are invalid."""


def _start_datetime(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as error:
            raise BackupSettingsError("Startzeit braucht eine Zeitzone") from error
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise BackupSettingsError("Startzeit braucht eine Zeitzone")
    return value.astimezone(timezone.utc)


def normalize_backup_settings(values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize backup settings without accessing the filesystem."""
    if not isinstance(values, Mapping):
        raise BackupSettingsError("Backup-Einstellungen sind ungültig")
    missing = set(("path", "every", "unit", "start", "keep")) - values.keys()
    if "path" in missing:
        raise BackupSettingsError(_backup_dir_error)
    if "every" in missing:
        raise BackupSettingsError("Intervall muss eine ganze Zahl sein")
    if "unit" in missing:
        raise BackupSettingsError("Unbekannte Einheit: None")
    if "start" in missing:
        raise BackupSettingsError("Startzeit braucht eine Zeitzone")
    if "keep" in missing:
        raise BackupSettingsError("Aufbewahren: 1 bis 365 Backups")

    path = values["path"]
    if not isinstance(path, str):
        raise BackupSettingsError(_backup_dir_error)
    path = path.strip()
    if path and not (path.startswith("/") or PureWindowsPath(path).is_absolute()):
        raise BackupSettingsError(_backup_dir_error)

    every = values["every"]
    unit = values["unit"]
    start = values["start"]
    if (every is None and unit is None and start is None):
        normalized_every, normalized_unit, normalized_start = None, None, None
    elif every is None or unit is None or start is None:
        raise BackupSettingsError("Zeitplan: Intervall, Einheit und Start gemeinsam angeben")
    else:
        try:
            normalized_every, normalized_unit = normalize_interval(every, unit)
        except ScheduleError as error:
            raise BackupSettingsError(str(error)) from error
        normalized_start = _start_datetime(start).strftime("%Y-%m-%dT%H:%M:%SZ")

    keep = values["keep"]
    if type(keep) is not int or not 1 <= keep <= 365:
        raise BackupSettingsError("Aufbewahren: 1 bis 365 Backups")
    return {
        "path": path,
        "every": normalized_every,
        "unit": normalized_unit,
        "start": normalized_start,
        "keep": keep,
    }


def _write_test_file(test_file: Path) -> None:
    created = False
    try:
        with test_file.open("xb") as stream:
            created = True
            stream.write(b"marathon")
    finally:
        if created:
            try:
                test_file.unlink()
            except FileNotFoundError:
                pass


def check_backup_dir(path: str, timeout_s: float = 10.0, engine: Engine | None = None) -> None:
    """Resolve an optional share and create and remove a probe within one deadline."""
    probe_name = f".marathon-write-test-{secrets.token_hex(8)}"
    errors: list[Exception] = []
    stop = threading.Event()

    def write_probe() -> None:
        try:
            resolved = path if engine is None else server_share_path(engine, path, timeout_s=timeout_s, stop=stop)
            if not stop.is_set():
                _write_test_file(Path(resolved) / probe_name)
        except Exception as error:
            errors.append(error)

    worker = threading.Thread(target=write_probe, daemon=True)
    worker.start()
    worker.join(timeout_s)
    if worker.is_alive():
        stop.set()
        raise BackupSettingsError(f"Backup-Ordner antwortet nicht: {path}")
    if errors:
        error = errors[0]
        if (isinstance(error, ShareLoginFailed) and error.error_number in (995, 1460)) or (
            isinstance(error, OSError) and getattr(error, "winerror", None) in (995, 1460)
        ):
            raise BackupSettingsError(f"Backup-Ordner antwortet nicht: {path}") from error
        if isinstance(error, (OSError, ShareLoginDenied, ShareLoginFailed)):
            raise BackupSettingsError(f"Backup-Ordner: kein Schreibzugriff auf {path}") from error
        raise error


def get_backup_settings(connection: Connection) -> dict[str, Any]:
    """Return stored backup settings overlaid on their defaults."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": backup_setting_key}
    ).scalar_one_or_none()
    settings = default_backup_settings()
    if value is None:
        return settings
    if not isinstance(value, Mapping):
        raise BackupSettingsError("Backup-Einstellungen sind ungültig")
    settings.update(value)
    return settings


def save_backup_settings(
    connection: Connection,
    values: Mapping[str, Any],
    *,
    check_dir: Callable[[str], None] = check_backup_dir,
) -> dict[str, Any]:
    """Validate, check, and persist backup settings."""
    settings = normalize_backup_settings(values)
    if settings["path"]:
        check_dir(settings["path"])
    statement = text(
        "INSERT INTO settings (key, value) VALUES (:key, :value) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
    ).bindparams(bindparam("value", type_=JSONB))
    connection.execute(statement, {"key": backup_setting_key, "value": settings})
    return settings


def validate_backup_password(password: str) -> None:
    """Validate the length and line-break rules for a backup password."""
    if not isinstance(password, str) or len(password) < 12:
        raise BackupSettingsError("Backup-Passwort: mindestens 12 Zeichen")
    if len(password) > 1024:
        raise BackupSettingsError("Backup-Passwort ist zu lang (max. 1024 Zeichen)")
    if "\n" in password or "\r" in password:
        raise BackupSettingsError("Backup-Passwort darf keinen Zeilenumbruch enthalten")


def _password_path(file: Path | None) -> Path:
    return backup_password_file if file is None else file


def backup_password_is_set(file: Path | None = None) -> bool:
    """Return whether the selected backup password file contains a password."""
    try:
        return bool(read_backup_password(file))
    except OSError:
        return False


def read_backup_password(file: Path | None = None) -> str:
    """Read the password, removing only one final line-feed if present."""
    try:
        with _password_path(file).open("r", encoding="utf-8", newline="") as stream:
            password = stream.read()
    except FileNotFoundError:
        return ""
    return password[:-1] if password.endswith("\n") else password


def write_backup_password(password: str, file: Path | None = None) -> None:
    """Atomically write a validated backup password to its private file."""
    validate_backup_password(password)
    password_file = _password_path(file)
    password_file.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=password_file.parent,
            prefix=_password_file_prefix,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            if os.name != "nt":
                os.fchmod(temporary_file.fileno(), 0o600)
            temporary_file.write(password)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, password_file)
    except BaseException:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
        raise


def auto_status(settings: Mapping[str, Any], password_set: bool) -> dict[str, Any]:
    """Return whether automatic backups are configured and the first missing reason."""
    path = settings.get("path")
    if not isinstance(path, str) or not path.strip():
        return {"active": False, "reason": "kein Backup-Ordner eingetragen"}
    if settings.get("every") is None:
        return {"active": False, "reason": "kein Zeitplan eingetragen"}
    return {"active": True, "reason": None}


# MAIN

def main() -> None:
    return None


# EXEC
if __name__ == "__main__":
    main()
