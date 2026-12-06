"""Admin API tests for restoring server backups."""

# IMPORTS
import json
import threading
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from auth_helpers import sign_in
from marathon.backup_archive import write_backup
from marathon.common.version import app_version
from marathon.server import app as app_module
from marathon.server import backup_settings, restore_prepare
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.backup import BackupRunner
from marathon.server.restore_prepare import RestorePreparer


# CONFIG
_PASSWORD = "a sufficiently long backup password"
_HEADER = {
    "version": app_version,
    "role": "prod",
    "created_at": "2026-12-05T10:11:12Z",
    "trigger": "manual",
}
_MANIFEST = {
    "version": app_version,
    "schema": "0001_initial",
    "role": "prod",
    "created_at": "2026-12-05T10:11:12Z",
    "trigger": "manual",
    "prod_root_ca": None,
}


# TEST HELPERS
def _write_backup(path):
    with path.open("wb") as target:
        write_backup(
            target,
            _PASSWORD,
            _HEADER,
            _MANIFEST,
            [("db.dump", b"database dump"), ("settings.json", b"{}")],
            chunk_size=1024,
        )
    return path


def _wait_for_status(client, predicate, timeout_s=30):
    deadline = time.monotonic() + timeout_s
    result = None
    while time.monotonic() < deadline:
        response = client.get("/api/v1/backup")
        assert response.status_code == 200, response.text
        result = response.json()
        if predicate(result):
            return result
        time.sleep(0.05)
    raise AssertionError(f"Restore status timed out: {result}")


def _payload(path, **overrides):
    return {
        "path": str(path),
        "password": _PASSWORD,
        "restore_settings": True,
        "restore_data": True,
        "use_password": False,
        **overrides,
    }


# TESTS
def test_post_restore_prepares_in_background_and_requests_exit(db_engine, tmp_path, monkeypatch):
    restore_dir = tmp_path / ".data" / "restore"
    update_dir = tmp_path / ".data" / "update"
    backup_path = _write_backup(tmp_path / "backup.mbak")
    exit_calls = []
    password_file = tmp_path / ".data" / "backup.pass"
    monkeypatch.setattr(backup_settings, "backup_password_file", password_file)
    runner = BackupRunner(
        lambda: db_engine,
        "prod",
        root=tmp_path,
        directory=tmp_path / ".data" / "backup",
        password_file=password_file,
    )
    preparer = RestorePreparer(
        lambda: db_engine,
        "prod",
        runner,
        lambda: exit_calls.append(True),
        directory=restore_dir,
        update_dir=update_dir,
    )
    extract_started = threading.Event()
    continue_extract = threading.Event()
    original_extract = restore_prepare.extract_backup

    def held_extract(*args, **kwargs):
        extract_started.set()
        assert continue_extract.wait(5)
        return original_extract(*args, **kwargs)

    monkeypatch.setattr(restore_prepare, "extract_backup", held_extract)
    app = create_app(engine=db_engine, backup_runner=runner, restore_preparer=preparer)
    sign_in(app)

    with TestClient(app) as client:
        response = client.post("/api/v1/backup/restore", json=_payload(backup_path))
        assert response.status_code == 202, response.text
        assert response.json()["restore"]["state"] == "preparing"
        assert extract_started.wait(5)
        continue_extract.set()
        status = _wait_for_status(client, lambda value: value["restore"] is not None and value["restore"]["state"] == "restarting")
        assert status["restore"]["state"] == "restarting"
        assert exit_calls == [True]
        state = json.loads((restore_dir / "state.json").read_text(encoding="utf-8"))
        assert state["requested_by"] == "admin@test.local"
        assert state["restore_settings"] is True
        assert state["restore_data"] is True


def test_post_restore_reports_conflicts_and_invalid_inputs(db_engine, tmp_path, monkeypatch, caplog):
    restore_dir = tmp_path / ".data" / "restore"
    update_dir = tmp_path / ".data" / "update"
    backup_path = _write_backup(tmp_path / "backup.mbak")
    password_file = tmp_path / ".data" / "backup.pass"
    monkeypatch.setattr(backup_settings, "backup_password_file", password_file)
    runner = BackupRunner(
        lambda: db_engine,
        "prod",
        root=tmp_path,
        directory=tmp_path / ".data" / "backup",
        password_file=password_file,
    )
    preparer = RestorePreparer(
        lambda: db_engine, "prod", runner, lambda: None,
        directory=restore_dir, update_dir=update_dir,
    )
    app = create_app(engine=db_engine, backup_runner=runner, restore_preparer=preparer)
    sign_in(app)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/backup/restore", json=_payload(backup_path, restore_settings=False, restore_data=False)
        )
        assert response.status_code == 422
        assert response.json() == {"detail": "Bitte „Einstellungen“ oder „Daten“ wählen"}

        response = client.post(
            "/api/v1/backup/restore", json=_payload(backup_path, password="wrong password")
        )
        assert response.status_code == 422
        assert response.json() == {"detail": "Passwort falsch oder Backup beschädigt"}
        assert "wrong password" not in response.text
        assert "wrong password" not in caplog.text
        assert not (restore_dir / "state.json").exists()

        update_dir.mkdir(parents=True)
        (update_dir / "state.json").write_text("{}", encoding="utf-8")
        response = client.post("/api/v1/backup/restore", json=_payload(backup_path))
        assert response.status_code == 409
        assert response.json() == {"detail": "Ein Update läuft gerade"}


def test_get_backup_reports_failed_restore_preparation(db_engine, tmp_path, monkeypatch):
    restore_dir = tmp_path / ".data" / "restore"
    backup_path = _write_backup(tmp_path / "backup.mbak")
    password_file = tmp_path / ".data" / "backup.pass"
    monkeypatch.setattr(backup_settings, "backup_password_file", password_file)
    runner = BackupRunner(
        lambda: db_engine, "prod", root=tmp_path,
        directory=tmp_path / ".data" / "backup", password_file=password_file,
    )
    preparer = RestorePreparer(
        lambda: db_engine, "prod", runner, lambda: None,
        directory=restore_dir, update_dir=tmp_path / ".data" / "update",
    )

    def fail_extract(*args, **kwargs):
        raise ValueError("preparation failed")

    monkeypatch.setattr(restore_prepare, "extract_backup", fail_extract)
    app = create_app(engine=db_engine, backup_runner=runner, restore_preparer=preparer)
    sign_in(app)

    with TestClient(app) as client:
        response = client.post("/api/v1/backup/restore", json=_payload(backup_path))
        assert response.status_code == 202, response.text
        status = _wait_for_status(client, lambda value: value["last_restore"] is not None)
        assert status["restore"] is None
        assert status["last_restore"]["ok"] is False
        assert status["last_restore"]["message"] == "Einspielen fehlgeschlagen: preparation failed"


def test_restore_api_requires_admin(db_engine, tmp_path):
    app = create_app(engine=db_engine)
    sign_in(app, AuthUser("test-user", "user@test.local", "Test User", "user", "session"))

    with TestClient(app) as client:
        response = client.post("/api/v1/backup/restore", json=_payload(tmp_path / "backup.mbak"))
        assert response.status_code == 403
        assert response.json() == {"detail": "Nur für Admins"}


def test_lifespan_recovers_restore_before_proxy_and_stops_preparer(db_engine, monkeypatch):
    events = []

    class FakeRestorePreparer:
        def status(self):
            return {"restore": None, "last_restore": None}

        def stop(self, timeout_s):
            events.append(("restore_stop", timeout_s))
            return True

    monkeypatch.setattr(app_module, "recover_on_start", lambda *args: events.append("recover"))
    monkeypatch.setattr(
        app_module,
        "get_proxy_config",
        lambda connection: events.append("proxy") or SimpleNamespace(
            public_url="", builtin=False, trusted_proxies=()
        ),
    )
    app = create_app(
        engine=db_engine,
        load_proxy=True,
        recover_restore=True,
        restore_preparer=FakeRestorePreparer(),
    )

    with TestClient(app):
        assert events[:2] == ["recover", "proxy"]
    assert events[-1] == ("restore_stop", 5.0)


def test_main_returns_restore_exit_code(monkeypatch, tmp_path):
    import marathon.server.__main__ as server_main

    config = SimpleNamespace(
        host="127.0.0.1", port=8080, engine=None, server_worker=None,
        worker_client=None, edit_lock=None, instance=SimpleNamespace(role="prod"),
        packages=SimpleNamespace(trusted_keys=()),
    )
    app = SimpleNamespace(state=SimpleNamespace(
        restart_requested=False, update_requested=False, restore_requested=False,
    ))
    monkeypatch.setattr(server_main, "load_server_config", lambda: config)
    (tmp_path / "index.html").write_text("ready", encoding="utf-8")
    monkeypatch.setattr(server_main, "default_static_dir", tmp_path)
    monkeypatch.setattr(server_main, "create_app", lambda **kwargs: app)
    exit_states = [
        {"restart_requested": True, "update_requested": True, "restore_requested": True},
        {"restart_requested": True, "update_requested": False, "restore_requested": True},
        {"restart_requested": True, "update_requested": False, "restore_requested": False},
    ]

    def set_exit_state(_app, _host, _port):
        _app.state.__dict__.update(exit_states.pop(0))

    monkeypatch.setattr(server_main, "serve", set_exit_state)
    assert server_main.main() == 76
    assert server_main.main() == 77
    assert server_main.main() == 75
