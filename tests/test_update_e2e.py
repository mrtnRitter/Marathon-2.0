"""Exercise the complete offline server-update flow."""

# IMPORTS
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from auth_helpers import sign_in
from marathon.common.version import app_version
from marathon.packaging import build_package, load_or_create_signing_key, runtime_platform
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.updates import UpdateWaiter, recover_on_start
import marathon.updater as updater


# FUNC
def _next_version() -> str:
    major, minor, patch = (int(part) for part in app_version.split("."))
    return f"{major}.{minor}.{patch + 1}"


def _create_package(tmp_path: Path, version: str) -> tuple[Path, str]:
    key_path = tmp_path / "signing.pem"
    public_key = load_or_create_signing_key(key_path)
    source_root = tmp_path / "payload-source"
    files = {
        "marathon/common/version.py": source_root / "marathon/common/version.py",
        "run.py": source_root / "run.py",
        "config/marathon.toml": source_root / "config/marathon.toml",
        "marathon/new_module.py": source_root / "marathon/new_module.py",
    }
    for path in files.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    files["marathon/common/version.py"].write_text(f'app_version = "{version}"\n', encoding="utf-8")
    files["run.py"].write_text("new runner\n", encoding="utf-8")
    files["config/marathon.toml"].write_text(
        '[database]\nhost = "127.0.0.1"\nport = 5433\nname = "main_db"\nuser = "main_user"\n',
        encoding="utf-8",
    )
    files["marathon/new_module.py"].write_text("new app\n", encoding="utf-8")
    wheel = tmp_path / "example-1.0-py3-none-any.whl"
    wheel.write_bytes(b"test wheel")
    package_path = build_package(
        files,
        [wheel],
        version,
        "a" * 40,
        key_path,
        tmp_path / "packages",
        datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc),
        python=runtime_platform()[0], platforms=(runtime_platform()[1],),
    )
    return package_path, public_key


def _create_project(root: Path) -> Path:
    (root / "marathon/common").mkdir(parents=True)
    (root / "marathon/common/version.py").write_text(
        f'app_version = "{app_version}"\n', encoding="utf-8"
    )
    (root / "run.py").write_text("old runner\n", encoding="utf-8")
    (root / "obsolete.txt").write_text("old app\n", encoding="utf-8")
    (root / ".venv").mkdir()
    (root / ".venv/keep.txt").write_text("old environment\n", encoding="utf-8")
    config = root / "config"
    config.mkdir()
    (config / "marathon.toml").write_text(
        '[database]\nhost = "127.0.0.1"\nport = 5433\nname = "main_db"\nuser = "main_user"\n',
        encoding="utf-8",
    )
    (config / "marathon.local.toml").write_text('[instance]\nrole = "prod"\n', encoding="utf-8")
    update_dir = root / ".data/update"
    update_dir.mkdir(parents=True)
    (root / ".data/postgres.pass").write_text("test-password\n", encoding="utf-8")
    return update_dir


def _insert_server_worker(db_engine) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workers (id, name, status, capabilities, skills, online) "
                "VALUES ('server-worker', 'Server', 'ready', :capabilities, :skills, true)"
            ).bindparams(bindparam("capabilities", type_=JSONB()), bindparam("skills", type_=JSONB())),
            {"capabilities": [], "skills": []},
        )


def _worker_status(db_engine) -> str | None:
    with db_engine.connect() as connection:
        return connection.execute(
            text("SELECT status FROM workers WHERE id = 'server-worker'")
        ).scalar_one_or_none()


def _fake_runner(calls: list, finish_code: int):
    def runner(command, **kwargs):
        calls.append((list(command), kwargs.copy()))
        executable = Path(command[0]).name
        if executable.startswith("pg_dump"):
            Path(command[command.index("-f") + 1]).write_bytes(b"database dump")
            return SimpleNamespace(returncode=0)
        if executable.startswith("pg_restore"):
            return SimpleNamespace(returncode=0)
        if "--update-finish" in command:
            return SimpleNamespace(returncode=finish_code)
        raise AssertionError(command)

    return runner


# TESTS
@pytest.mark.parametrize(("finish_code", "expected_ok"), [(0, True), (1, False)])
def test_update_e2e_stages_installs_recovers_and_rolls_back(
    tmp_path, db_engine, finish_code: int, expected_ok: bool
):
    version = _next_version()
    package_path, public_key = _create_package(tmp_path, version)
    root = tmp_path / "project"
    update_dir = _create_project(root)
    _insert_server_worker(db_engine)

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(
        static_dir=static_dir,
        engine=db_engine,
        instance_role="prod",
        update_dir=update_dir,
        sync_catalog=False,
        run_live=False,
    )
    app.state.trusted_keys = (public_key,)
    app.state.request_update = None
    sign_in(app, AuthUser("test-admin", "admin@test.local", "Test Admin", "admin", "session"))

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/update",
            content=package_path.read_bytes(),
            headers={"content-type": "application/octet-stream"},
        )

    assert response.status_code == 202, response.text
    assert (update_dir / "staged").is_dir()
    assert (update_dir / "state.json").is_file()
    assert json.loads((update_dir / "state.json").read_text(encoding="utf-8"))["state"] == "waiting"
    assert _worker_status(db_engine) == "draining"

    requested = Event()
    waiter = UpdateWaiter(lambda: db_engine, update_dir, requested.set, interval_s=0.01)
    waiter.start()
    try:
        assert requested.wait(3), "UpdateWaiter hat den Neustart nicht angefordert"
    finally:
        assert waiter.stop(timeout_s=3), "UpdateWaiter wurde nicht beendet"
    assert json.loads((update_dir / "state.json").read_text(encoding="utf-8"))["state"] == "installing"

    calls = []
    result = updater.apply_update(root, python="system-python", runner=_fake_runner(calls, finish_code))
    assert result["ok"] is expected_ok
    assert result["version"] == version
    assert json.loads((update_dir / "result.json").read_text(encoding="utf-8")) == result
    assert not (update_dir / "staged").exists()
    assert not (update_dir / "state.json").exists()
    assert any(Path(command[0]).name.startswith("pg_dump") for command, _ in calls)
    if expected_ok:
        assert result["message"] == f"Update auf {version} installiert"
        assert (root / "marathon/new_module.py").read_text(encoding="utf-8") == "new app\n"
        assert not (root / "obsolete.txt").exists()
        assert not any(Path(command[0]).name.startswith("pg_restore") for command, _ in calls)
    else:
        assert result["message"] == (
            f"Update auf {version} fehlgeschlagen, Version {app_version} wiederhergestellt: "
            "build.py --update-finish fehlgeschlagen (Exit-Code 1)"
        )
        assert (root / "run.py").read_text(encoding="utf-8") == "old runner\n"
        assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
        assert not (root / "marathon/new_module.py").exists()
        assert any(Path(command[0]).name.startswith("pg_restore") for command, _ in calls)

    recover_on_start(db_engine, update_dir, datetime(2026, 12, 3, 12, 1, tzinfo=timezone.utc))
    recovered = json.loads((update_dir / "result.json").read_text(encoding="utf-8"))
    assert recovered["applied"] is True
    assert recovered["version"] == version
    assert _worker_status(db_engine) == "ready"
    assert (root / "config/marathon.local.toml").read_text(encoding="utf-8") == '[instance]\nrole = "prod"\n'
    assert (root / ".venv/keep.txt").read_text(encoding="utf-8") == "old environment\n"
