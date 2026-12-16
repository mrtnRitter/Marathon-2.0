"""Admin API tests for server backups."""

# IMPORTS
import logging
import time

import pytest
from fastapi.testclient import TestClient

from auth_helpers import sign_in
from marathon.server import backup_settings
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.backup import BackupRunner


# CONFIG
_DEFAULT_SETTINGS = {"path": "", "every": None, "unit": None, "start": None, "keep": 14}


# TEST HELPERS
@pytest.fixture
def backup_app(db_engine, tmp_path, monkeypatch):
    password_file = tmp_path / ".data" / "backup.pass"
    monkeypatch.setattr(backup_settings, "backup_password_file", password_file)
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    runner = BackupRunner(
        lambda: db_engine,
        "prod",
        root=tmp_path,
        directory=tmp_path / ".data" / "backup",
        password_file=password_file,
    )
    app = create_app(static_dir=static_dir, engine=db_engine, backup_runner=runner)
    sign_in(app)
    return app, runner, password_file


def _settings(path: str = "", every=None, unit=None, start=None, keep: int = 14) -> dict:
    return {"path": path, "every": every, "unit": unit, "start": start, "keep": keep}


def _get(client):
    response = client.get("/api/v1/backup")
    assert response.status_code == 200, response.text
    return response.json()


# TESTS
def test_get_backup_returns_defaults_and_first_auto_reason(backup_app):
    app, _, _ = backup_app

    with TestClient(app) as client:
        assert _get(client) == {
            "settings": _DEFAULT_SETTINGS,
            "password_set": False,
            "auto": {"active": False, "reason": "kein Backup-Ordner eingetragen"},
            "next_run_at": None,
            "running": None,
            "last_result": None,
            "restore": None,
            "last_restore": None,
        }


def test_put_settings_validates_before_saving_and_checks_directory(backup_app, db_engine, tmp_path, monkeypatch):
    app, runner, _ = backup_app
    notified = []
    monkeypatch.setattr(runner, "notify_settings_changed", lambda: notified.append(True))

    with TestClient(app) as client:
        initial = _get(client)["settings"]
        checked_transaction_state = []
        check_backup_dir = backup_settings.check_backup_dir

        def check_outside_transaction(path, *, engine):
            checked_transaction_state.append(db_engine.pool.checkedout())
            check_backup_dir(path, engine=engine)

        monkeypatch.setattr(backup_settings, "check_backup_dir", check_outside_transaction)
        invalid_values = [
            (_settings("relative/backup"), r"Backup-Ordner: nur absoluter Pfad, z. B. \\server\backup\marathon"),
            (_settings("", every=2, unit="day"), "Zeitplan: Intervall, Einheit und Start gemeinsam angeben"),
            (
                _settings(str(tmp_path / "missing" / "backup")),
                f"Backup-Ordner: kein Schreibzugriff auf {tmp_path / 'missing' / 'backup'}",
            ),
            (_settings("", keep=0), "Aufbewahren: 1 bis 365 Backups"),
        ]
        for values, detail in invalid_values:
            response = client.put("/api/v1/backup/settings", json=values)
            assert response.status_code == 422
            assert response.json() == {"detail": detail}
            assert _get(client)["settings"] == initial
        assert checked_transaction_state == [0]
        assert notified == []

        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()
        response = client.put(
            "/api/v1/backup/settings",
            json=_settings(f" {backup_dir} ", keep=9),
        )
        assert response.status_code == 200, response.text
        assert response.json() == _get(client)
        assert response.json()["settings"] == _settings(str(backup_dir), keep=9)
        assert checked_transaction_state == [0, 0]
        assert notified == [True]


def test_put_password_validates_and_reports_password_state(backup_app, monkeypatch, caplog):
    app, runner, password_file = backup_app
    notified = []
    monkeypatch.setattr(runner, "notify_settings_changed", lambda: notified.append(True))

    with TestClient(app) as client:
        before = _get(client)
        invalid_values = [
            ("short", "Backup-Passwort: mindestens 12 Zeichen"),
            ("x" * 1025, "Backup-Passwort ist zu lang (max. 1024 Zeichen)"),
            ("line\nbreak-long", "Backup-Passwort darf keinen Zeilenumbruch enthalten"),
        ]
        for password, detail in invalid_values:
            response = client.put("/api/v1/backup/password", json={"password": password})
            assert response.status_code == 422
            assert response.json() == {"detail": detail}
            assert password not in response.text
            assert password not in caplog.text
            assert _get(client) == before
            assert not password_file.exists()
        assert notified == []

        password = "correct horse battery staple"
        response = client.put("/api/v1/backup/password", json={"password": password})
        assert response.status_code == 200, response.text
        assert response.json() == _get(client)
        assert response.json()["password_set"] is True
        assert password not in response.text
        assert password not in caplog.text
        assert password_file.read_text(encoding="utf-8") == password
        assert notified == [True]


def test_delete_password_is_idempotent_and_reports_password_state(backup_app, monkeypatch):
    app, runner, password_file = backup_app
    notified = []
    monkeypatch.setattr(runner, "notify_settings_changed", lambda: notified.append(True))

    with TestClient(app) as client:
        stored = client.put(
            "/api/v1/backup/password", json={"password": "correct horse battery staple"}
        )
        assert stored.status_code == 200, stored.text
        assert password_file.is_file()

        response = client.delete("/api/v1/backup/password")
        assert response.status_code == 200, response.text
        assert response.json() == _get(client)
        assert response.json()["password_set"] is False
        assert not password_file.exists()

        response = client.delete("/api/v1/backup/password")
        assert response.status_code == 200, response.text
        assert response.json()["password_set"] is False
        assert notified == [True, True, True]


def test_post_run_without_password_returns_accepted_and_preserves_other_conflicts(backup_app, tmp_path):
    app, runner, _ = backup_app
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    with TestClient(app) as client:
        response = client.post("/api/v1/backup/run")
        assert response.status_code == 409
        assert response.json() == {"detail": "Kein Backup-Ordner eingetragen"}
        settings_response = client.put(
            "/api/v1/backup/settings", json=_settings(str(backup_dir))
        )
        assert settings_response.status_code == 200, settings_response.text

        response = client.post("/api/v1/backup/run")
        assert response.status_code == 202, response.text
        assert response.json()["running"]["trigger"] == "manual"
        runner._manual_pending = False
        runner._manual_settings = None
        runner._manual_password = ""
        runner._running = {"trigger": "manual", "started_at": "2026-01-01T00:00:00Z"}
        response = client.post("/api/v1/backup/run")
        assert response.status_code == 409
        assert response.json() == {"detail": "Ein Backup läuft bereits"}

        runner._running = None
        runner._restore_reserved = True
        response = client.post("/api/v1/backup/run")
        assert response.status_code == 409
        assert response.json() == {"detail": "Ein Backup wird gerade eingespielt"}

        runner._restore_reserved = False
        response = client.post("/api/v1/backup/run")
        assert response.status_code == 202, response.text
        assert response.json() == _get(client)
        assert response.json()["running"]["trigger"] == "manual"


def test_manual_backup_runs_end_to_end(backup_app, db_engine, tmp_path):
    _, runner, _ = backup_app
    app = create_app(
        static_dir=tmp_path / "static",
        engine=db_engine,
        run_backup=True,
        backup_runner=runner,
    )
    sign_in(app)
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    with TestClient(app) as client:
        assert client.put(
            "/api/v1/backup/settings", json=_settings(str(backup_dir))
        ).status_code == 200
        assert client.put(
            "/api/v1/backup/password", json={"password": "correct horse battery staple"}
        ).status_code == 200
        response = client.post("/api/v1/backup/run")
        assert response.status_code == 202, response.text

        deadline = time.monotonic() + 60
        status = response.json()
        while time.monotonic() < deadline:
            status = _get(client)
            if status["running"] is None and status["last_result"] is not None:
                break
            time.sleep(0.1)

        assert status["running"] is None
        assert status["last_result"]["ok"] is True
        assert status["last_result"]["file"]
        assert (backup_dir / status["last_result"]["file"]).is_file()


def test_backup_api_requires_admin(backup_app):
    app, _, _ = backup_app

    with TestClient(app) as client:
        sign_in(app, AuthUser("test-user", "user@test.local", "Test User", "user", "session"))
        response = client.get("/api/v1/backup")
        assert response.status_code == 403
        assert response.json() == {"detail": "Nur für Admins"}
        response = client.delete("/api/v1/backup/password")
        assert response.status_code == 403

        app.dependency_overrides.clear()
        response = client.get("/api/v1/backup")
        assert response.status_code == 401
        assert response.json() == {"detail": "Nicht angemeldet"}


def test_lifespan_starts_and_stops_backup_runner(db_engine, tmp_path, caplog):
    events = []

    class FakeBackupRunner:
        def __init__(self, result: bool):
            self.result = result

        def start(self):
            events.append("start")

        def stop(self, timeout_s: float):
            events.append(("stop", timeout_s))
            return self.result

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")

    for run_backup, stop_result in ((False, False), (True, True)):
        events.clear()
        runner = FakeBackupRunner(stop_result)
        app = create_app(
            static_dir=static_dir,
            engine=db_engine,
            run_backup=run_backup,
            backup_runner=runner,
        )
        with caplog.at_level(logging.WARNING, logger="marathon.server"), TestClient(app):
            pass
        assert ("start" in events) is run_backup
        assert ("stop", 5.0) in events
        if not stop_result:
            assert any(
                record.name == "marathon.server"
                and record.getMessage() == "Backup-Dienst konnte nicht gestoppt werden"
                for record in caplog.records
            )
