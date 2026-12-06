"""End-to-end tests for backup staging, restore, and server startup."""

# IMPORTS
import json
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from marathon.common.version import app_version
from sqlalchemy import text
from sqlalchemy.engine import Engine

import marathon.restore as restore
import marathon.server.app as app_module
from marathon.server import backup
from marathon.server.restore_prepare import RestorePreparer, recover_on_start


# CONFIG
_password = "a sufficiently long backup password"


# FUNC
class _BackupRunnerStub:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False

    def reserve_restore(self) -> bool:
        return True

    def release_restore(self) -> None:
        return None

    def start(self) -> None:
        self.started = True

    def stop(self, timeout_s: float) -> bool:
        self.stopped = True
        return True


def _save_setting(engine: Engine, key: str, value: dict[str, Any]) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO settings (key, value) VALUES (:key, CAST(:value AS jsonb)) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
            ),
            {"key": key, "value": json.dumps(value)},
        )


def _read_setting(engine: Engine, key: str) -> Any:
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT value FROM settings WHERE key = :key"), {"key": key}
        ).scalar_one_or_none()


def _tree_signature(directory: Path) -> list[tuple[str, int, int]] | None:
    if not directory.exists():
        return None
    return sorted(
        (path.relative_to(directory).as_posix(), path.stat().st_mtime_ns, path.stat().st_size)
        for path in directory.rglob("*")
        if path.is_file()
    )


# TESTS
def test_backup_restore_prepare_apply_and_start_recover_settings(tmp_path, db_engine, monkeypatch):
    project_root = tmp_path / "project"
    backup_directory = tmp_path / "backups"
    state_directory = project_root / ".data" / "backup"
    backup_time = datetime.now(timezone.utc)
    restore_directory = project_root / ".data" / "restore"
    _save_setting(db_engine, "backup_e2e", {"source": "archive"})

    def export_database(_engine, path: Path, _should_stop):
        path.write_bytes(b"test database dump")
        return {"revision": "test-revision"}

    monkeypatch.setattr(backup, "export_database", export_database)
    backup_result = backup.run_backup(
        db_engine,
        settings={"path": str(backup_directory), "keep": 14},
        password=_password,
        role="dev",
        trigger="manual",
        now=backup_time,
        should_stop=lambda: False,
        root=project_root,
        directory=state_directory,
    )
    backup_path = backup_directory / backup_result["file"]
    assert backup_result["ok"] is True
    assert backup_path.is_file()

    _save_setting(db_engine, "backup_e2e", {"source": "current"})
    _save_setting(db_engine, "backup_e2e_extra", {"remove": True})
    backup_runner = _BackupRunnerStub()
    requested_at = datetime.now(timezone.utc)
    prepared = threading.Event()
    preparer = RestorePreparer(
        lambda: db_engine,
        "dev",
        backup_runner,
        prepared.set,
        directory=restore_directory,
        update_dir=tmp_path / "updates",
        clock=lambda: requested_at,
    )
    preparer.start(
        path=str(backup_path),
        password=_password,
        restore_settings=True,
        restore_data=False,
        use_password=True,
        requested_by="backup-e2e",
    )

    assert prepared.wait(10), "Restore preparation did not finish"
    staged = restore_directory / "staged"
    state = json.loads((restore_directory / "state.json").read_text(encoding="utf-8"))
    assert state == {
        "state": "restarting",
        "restore_settings": True,
        "restore_data": False,
        "backup_file": str(backup_path),
        "backup_version": app_version,
        "backup_created_at": backup_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "requested_by": "backup-e2e",
        "requested_at": requested_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    assert json.loads((staged / "apply_settings.json").read_text(encoding="utf-8"))["backup_e2e"] == {
        "source": "archive"
    }
    assert (staged / "backup.pass").read_text(encoding="utf-8") == _password

    def database_runner(command, **_kwargs):
        assert command[-2] == "export"
        Path(command[-1]).write_bytes(b"pre-restore database dump")
        return subprocess.CompletedProcess(command, 0, "", "")

    apply_result = restore.apply_restore(project_root, runner=database_runner)
    assert apply_result["ok"] is True
    assert apply_result["message"].endswith(": Einstellungen")
    assert (project_root / ".data" / "backup.pass").read_text(encoding="utf-8") == _password
    assert (restore_directory / "apply_settings.json").is_file()
    assert not staged.exists()

    recover_on_start(db_engine, restore_directory, datetime.now(timezone.utc))

    assert _read_setting(db_engine, "backup_e2e") == {"source": "archive"}
    assert _read_setting(db_engine, "backup_e2e_extra") is None
    assert json.loads((restore_directory / "result.json").read_text(encoding="utf-8"))["ok"] is True
    assert not (restore_directory / "apply_settings.json").exists()
    assert not (restore_directory / "state.json").exists()


def test_app_start_runs_backup_and_recovers_only_under_test_data(tmp_path, db_engine, monkeypatch):
    restore_directory = tmp_path / ".data" / "restore"
    restore_directory.mkdir(parents=True)
    settings_path = restore_directory / "apply_settings.json"
    settings_path.write_text(json.dumps({"app_start_e2e": {"source": "temporary"}}), encoding="utf-8")
    monkeypatch.setattr(app_module, "restore_dir", restore_directory)
    backup_runner = _BackupRunnerStub()

    class RestorePreparerStub:
        def stop(self, timeout_s: float) -> bool:
            return True

    repo_data = app_module.root_dir / ".data"
    repo_data_before = _tree_signature(repo_data)
    app = app_module.create_app(
        engine=db_engine,
        run_backup=True,
        backup_runner=backup_runner,
        recover_restore=True,
        restore_preparer=RestorePreparerStub(),
    )

    with TestClient(app):
        assert backup_runner.started is True
        assert _read_setting(db_engine, "app_start_e2e") == {"source": "temporary"}
        assert not settings_path.exists()

    repo_data_after = _tree_signature(repo_data)
    assert backup_runner.stopped is True
    assert repo_data_after == repo_data_before
