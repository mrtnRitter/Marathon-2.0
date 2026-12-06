"""Tests for backup settings and password persistence."""

import os
import stat
import threading
import time
from datetime import datetime

import pytest
from sqlalchemy import text

from marathon.server import backup_settings


def _valid_settings(**changes):
    values = {
        "path": "/srv/backups",
        "every": 2,
        "unit": "days",
        "start": "2026-06-01T12:30:00+02:00",
        "keep": 14,
    }
    values.update(changes)
    return values


def test_default_settings_are_independent_and_schedule_normalizes_to_utc():
    first = backup_settings.default_backup_settings()
    second = backup_settings.default_backup_settings()
    first["path"] = "/changed"

    assert second == {"path": "", "every": None, "unit": None, "start": None, "keep": 14}
    assert backup_settings.normalize_backup_settings(
        _valid_settings(path=r"  \\server\backup\marathon  ", every=60, unit="minutes")
    ) == {
        "path": r"\\server\backup\marathon",
        "every": 1,
        "unit": "hours",
        "start": "2026-06-01T10:30:00Z",
        "keep": 14,
    }
    assert backup_settings.normalize_backup_settings(
        {"path": " /backups/ ", "every": None, "unit": None, "start": None, "keep": 1}
    ) == {"path": "/backups/", "every": None, "unit": None, "start": None, "keep": 1}


def test_normalize_backup_settings_error_texts():
    cases = [
        ({"path": "relative", "every": None, "unit": None, "start": None, "keep": 14},
         "Backup-Ordner: nur absoluter Pfad, z. B. \\\\server\\backup\\marathon"),
        (_valid_settings(every=1, unit=None, start=None),
         "Zeitplan: Intervall, Einheit und Start gemeinsam angeben"),
        (_valid_settings(every=True), "Intervall muss eine ganze Zahl sein"),
        (_valid_settings(every=0), "Intervall muss mindestens 1 sein"),
        (_valid_settings(every=366), "Intervall zu groß: höchstens 365 Tage"),
        (_valid_settings(unit="years"), "Unbekannte Einheit: years"),
        (_valid_settings(start=datetime(2026, 6, 1, 12, 30)), "Startzeit braucht eine Zeitzone"),
        (_valid_settings(start="not-a-date"), "Startzeit braucht eine Zeitzone"),
        (_valid_settings(keep=0), "Aufbewahren: 1 bis 365 Backups"),
        (_valid_settings(keep=366), "Aufbewahren: 1 bis 365 Backups"),
        (_valid_settings(keep=True), "Aufbewahren: 1 bis 365 Backups"),
    ]
    for values, message in cases:
        with pytest.raises(backup_settings.BackupSettingsError) as error:
            backup_settings.normalize_backup_settings(values)
        assert str(error.value) == message


def test_normalize_backup_settings_missing_keys_and_ignores_unknown_keys():
    missing_errors = {
        "path": "Backup-Ordner: nur absoluter Pfad, z. B. \\\\server\\backup\\marathon",
        "every": "Intervall muss eine ganze Zahl sein",
        "unit": "Unbekannte Einheit: None",
        "start": "Startzeit braucht eine Zeitzone",
        "keep": "Aufbewahren: 1 bis 365 Backups",
    }
    for missing, message in missing_errors.items():
        values = _valid_settings()
        del values[missing]
        with pytest.raises(backup_settings.BackupSettingsError) as error:
            backup_settings.normalize_backup_settings(values)
        assert str(error.value) == message

    assert backup_settings.normalize_backup_settings(
        _valid_settings(unused="ignored")
    )["path"] == "/srv/backups"


def test_check_backup_dir_creates_and_removes_probe_and_maps_oserror(tmp_path):
    backup_settings.check_backup_dir(str(tmp_path))
    assert list(tmp_path.iterdir()) == []

    missing = tmp_path / "missing"
    with pytest.raises(backup_settings.BackupSettingsError) as error:
        backup_settings.check_backup_dir(str(missing))
    assert str(error.value) == f"Backup-Ordner: kein Schreibzugriff auf {missing}"


def test_check_backup_dir_timeout_does_not_wait_for_blocked_write(tmp_path, monkeypatch):
    never_set = threading.Event()

    def blocked_write(_path):
        never_set.wait()

    monkeypatch.setattr(backup_settings, "_write_test_file", blocked_write)
    started = time.monotonic()
    with pytest.raises(backup_settings.BackupSettingsError) as error:
        backup_settings.check_backup_dir(str(tmp_path), timeout_s=0.2)
    assert str(error.value) == f"Backup-Ordner antwortet nicht: {tmp_path}"
    assert time.monotonic() - started < 2


def test_save_and_get_backup_settings_and_keep_database_unchanged_on_error(db_engine):
    with db_engine.begin() as connection:
        saved = backup_settings.save_backup_settings(
            connection, _valid_settings(), check_dir=lambda _path: None
        )
        assert saved == backup_settings.get_backup_settings(connection)
        before = connection.execute(
            text("SELECT value FROM settings WHERE key = 'backup'")
        ).scalar_one()

        with pytest.raises(backup_settings.BackupSettingsError):
            backup_settings.save_backup_settings(
                connection, _valid_settings(path="relative"), check_dir=lambda _path: None
            )

        after = connection.execute(
            text("SELECT value FROM settings WHERE key = 'backup'")
        ).scalar_one()
        assert after == before

    with db_engine.connect() as connection:
        assert backup_settings.get_backup_settings(connection) == saved


def test_get_backup_settings_returns_defaults_when_unset(db_engine):
    with db_engine.connect() as connection:
        assert backup_settings.get_backup_settings(connection) == backup_settings.default_backup_settings()


def test_backup_password_validation_error_texts():
    for password, message in [
        ("short", "Backup-Passwort: mindestens 12 Zeichen"),
        ("x" * 1025, "Backup-Passwort ist zu lang (max. 1024 Zeichen)"),
        ("long-enough\npassword", "Backup-Passwort darf keinen Zeilenumbruch enthalten"),
        ("long-enough\rpassword", "Backup-Passwort darf keinen Zeilenumbruch enthalten"),
    ]:
        with pytest.raises(backup_settings.BackupSettingsError) as error:
            backup_settings.validate_backup_password(password)
        assert str(error.value) == message


def test_backup_password_file_round_trip_and_permissions(tmp_path, monkeypatch):
    password_file = tmp_path / "nested" / "backup.pass"
    monkeypatch.setattr(backup_settings, "backup_password_file", password_file)

    assert backup_settings.read_backup_password() == ""
    assert not backup_settings.backup_password_is_set()
    backup_settings.write_backup_password("a-long-backup-password")

    assert password_file.read_text(encoding="utf-8") == "a-long-backup-password"
    assert backup_settings.read_backup_password() == "a-long-backup-password"
    assert backup_settings.backup_password_is_set()
    if os.name != "nt":
        assert stat.S_IMODE(password_file.stat().st_mode) == 0o600

    password_file.write_text("password-with-final-newline  \n", encoding="utf-8")
    assert backup_settings.read_backup_password() == "password-with-final-newline  "


def test_auto_status_reports_first_missing_requirement():
    base = {"path": "/backups", "every": 1}
    assert backup_settings.auto_status({**base, "path": ""}, True) == {
        "active": False, "reason": "kein Backup-Ordner eingetragen"
    }
    assert backup_settings.auto_status(base, False) == {
        "active": False, "reason": "kein Backup-Passwort gesetzt"
    }
    assert backup_settings.auto_status({"path": "/backups", "every": None}, True) == {
        "active": False, "reason": "kein Zeitplan eingetragen"
    }
    assert backup_settings.auto_status(base, True) == {"active": True, "reason": None}
