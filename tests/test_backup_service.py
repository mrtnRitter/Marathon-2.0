"""Tests for encrypted server backup creation and scheduling."""

# IMPORTS
import io
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from marathon.backup_archive import extract_backup, read_header
from marathon.server import backup
from marathon.server import config as server_config, microsoft365 as microsoft365_module
from marathon.server.schedule import next_occurrence


# CONFIG
PASSWORD = "a sufficiently long backup password"
NOW = datetime(2026, 12, 6, 10, 11, 12, tzinfo=timezone.utc)


# FUNC
def _set_settings(engine, values: dict) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO settings (key, value) VALUES ('backup', CAST(:value AS jsonb)) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
            ),
            {"value": json.dumps(values)},
        )


def _configured_settings(directory: Path, **updates) -> dict:
    values = {"path": str(directory), "every": None, "unit": None, "start": None, "keep": 14}
    values.update(updates)
    return values


def _wait_for(predicate, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def _stub_archive(monkeypatch, *, data: bytes = b"backup-data") -> None:
    def write(target, password, header, manifest, entries, *, should_stop, chunk_size):
        target.write(data)
        return {**manifest, "files": []}

    def export(engine, path, should_stop):
        path.write_bytes(b"dump")
        return {"revision": "test-revision"}

    monkeypatch.setattr(backup, "write_backup", write)
    monkeypatch.setattr(backup, "export_database", export)


def _run_backup(db_engine, root: Path, directory: Path, *, trigger: str = "manual", **kwargs) -> dict:
    return backup.run_backup(
        db_engine,
        settings=kwargs.pop("settings", {"path": str(directory), "keep": 14}),
        password=kwargs.pop("password", PASSWORD),
        role=kwargs.pop("role", "dev"),
        trigger=trigger,
        now=kwargs.pop("now", NOW),
        should_stop=kwargs.pop("should_stop", lambda: False),
        root=root,
        directory=directory,
        **kwargs,
    )


def _make_runner(db_engine, directory: Path, *, run, clock=lambda: NOW, password_set=True, settings=None):
    directory.mkdir(parents=True, exist_ok=True)
    _set_settings(db_engine, settings or _configured_settings(directory))
    password_file = directory.parent / "backup.pass"
    if password_set:
        password_file.write_text(PASSWORD, encoding="utf-8")
    runner = backup.BackupRunner(
        lambda: db_engine,
        "dev",
        root=directory.parent,
        directory=directory,
        password_file=password_file,
        clock=clock,
        tz=timezone.utc,
        run=run,
    )
    return runner, password_file


def _start_runner(runner) -> None:
    runner.start()
    assert _wait_for(lambda: runner._settings is not None)


# TESTS
def test_backup_file_name_converts_to_utc_and_uses_trigger():
    local = datetime(2026, 12, 6, 11, 11, 12, tzinfo=timezone(timedelta(hours=1)))
    assert backup.backup_file_name("dev", local, "auto") == "marathon-backup-dev-20261206T101112Z-auto.mbak"


def test_format_size_uses_binary_units_and_comma_decimal():
    assert [backup.format_size(value) for value in (512, 1536, 1048576, 1024**5)] == [
        "512 B", "1,5 KB", "1 MB", "1024 TB"
    ]


def test_read_last_result_returns_state_payload(tmp_path: Path):
    directory = tmp_path / "backup"
    directory.mkdir()
    expected = {"trigger": "manual", "ok": True}
    (directory / "state.json").write_text(json.dumps({"last_result": expected}), encoding="utf-8")
    assert backup.read_last_result(directory) == expected
    assert backup.read_last_result(tmp_path / "missing") is None


def test_run_backup_writes_full_archive_and_dev_sources(db_engine, tmp_path: Path):
    root = tmp_path / "root"
    directory = tmp_path / "backups"
    (root / "config").mkdir(parents=True)
    (root / ".data" / "signing").mkdir(parents=True)
    (root / ".data" / "client").mkdir(parents=True)
    (root / ".cert" / "caddy" / "pki").mkdir(parents=True)
    (root / "config" / "marathon.local.toml").write_text("[local]\nvalue = 1\n", encoding="utf-8")
    (root / ".data" / "smtp.pass").write_text("smtp-secret", encoding="utf-8")
    (root / ".data" / "microsoft365.json").write_text("{}", encoding="utf-8")
    (root / ".data" / "signing" / "package_ed25519.pem").write_bytes(b"signing-key")
    (root / ".data" / "client" / "MarathonWorker.exe").write_bytes(b"client")
    (root / ".data" / "client" / "client.json").write_text("{}", encoding="utf-8")
    (root / ".cert" / "caddy" / "pki" / "root.crt").write_bytes(b"root-cert")
    try:
        (root / ".data" / "client" / "linked.json").symlink_to(root / ".data" / "client" / "client.json")
    except (OSError, NotImplementedError):
        pass
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('backup-test', CAST(:value AS jsonb))"),
            {"value": json.dumps({"text": "Grüße", "enabled": True})},
        )
        revision = connection.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one()

    result = _run_backup(db_engine, root, directory)
    archive_path = directory / result["file"]
    restored = tmp_path / "restored"
    with archive_path.open("rb") as source:
        header = read_header(io.BytesIO(source.read()))
    with archive_path.open("rb") as source:
        manifest = extract_backup(source, PASSWORD, restored)
    entries = {path.relative_to(restored).as_posix(): path.read_bytes() for path in restored.rglob("*") if path.is_file()}

    assert result == backup.read_last_result(directory)
    assert result["ok"] is True
    assert result["file"] == "marathon-backup-dev-20261206T101112Z-manual.mbak"
    assert result["message"] == f"Backup erstellt: {result['file']} ({backup.format_size(result['size'])})"
    assert result["started_at"] == "2026-12-06T10:11:12Z"
    assert result["finished_at"].endswith("Z")
    assert header["created_at"] == manifest["created_at"] == result["started_at"]
    assert manifest["schema"] == revision
    assert manifest["version"] == backup.app_version
    assert manifest["role"] == "dev" and manifest["trigger"] == "manual"
    assert manifest["prod_root_ca"] is None
    expected_paths = {
        "db.dump", "settings.json", "files/local.toml", "files/smtp.pass", "files/microsoft365.json",
        "files/cert/caddy/pki/root.crt", "files/client/MarathonWorker.exe",
        "files/client/client.json", "files/signing/package_ed25519.pem",
    }
    assert expected_paths <= set(entries)
    assert "files/prod-root.crt" not in entries
    assert "files/client/linked.json" not in entries
    prod_entries, prod_root_ca = backup._source_entries(root.resolve(), "prod")
    assert "files/signing/package_ed25519.pem" not in {name for name, _source in prod_entries}
    assert "files/prod-root.crt" not in {name for name, _source in prod_entries}
    assert prod_root_ca is None
    assert entries["db.dump"]
    assert json.loads(entries["settings.json"])["backup-test"] == {"text": "Grüße", "enabled": True}
    assert [item["path"] for item in manifest["files"]] == sorted(item["path"] for item in manifest["files"])
    assert not (directory / "work").exists()


def test_run_backup_without_password_writes_plain_restorable_archive(db_engine, tmp_path: Path):
    root, directory = tmp_path / "root", tmp_path / "backups"
    result = _run_backup(db_engine, root, directory, password=None)
    archive_path = directory / result["file"]
    archive_bytes = archive_path.read_bytes()
    restored = tmp_path / "restored"

    assert result["ok"] is True
    assert archive_bytes.startswith(b"PK\x03\x04")
    manifest = extract_backup(io.BytesIO(archive_bytes), "", restored)
    assert manifest["role"] == "dev"
    assert (restored / "db.dump").is_file()


def test_source_collection_skips_symlinked_directory_roots(tmp_path: Path):
    root = tmp_path / "root"
    external = tmp_path / "external"
    (external / "config").mkdir(parents=True)
    (external / "config" / "marathon.local.toml").write_text("outside", encoding="utf-8")
    root.mkdir()
    try:
        (root / "config").symlink_to(external / "config", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")

    entries, prod_root_ca = backup._source_entries(root.resolve(), "dev")

    assert entries == []
    assert prod_root_ca is None


def test_run_backup_cleans_own_part_files_and_work_directory(db_engine, tmp_path: Path, monkeypatch):
    _stub_archive(monkeypatch)
    root, directory = tmp_path / "root", tmp_path / "backup"
    directory.mkdir()
    own_part = directory / "marathon-backup-dev-stale-auto.mbak.part"
    other_part = directory / "marathon-backup-prod-stale-auto.mbak.part"
    own_part.write_bytes(b"stale")
    other_part.write_bytes(b"keep")
    work = directory / "work"
    work.mkdir()
    (work / "old.dump").write_bytes(b"old")

    result = _run_backup(db_engine, root, directory)

    assert result["ok"] is True
    assert not own_part.exists()
    assert other_part.read_bytes() == b"keep"
    assert not work.exists()


def test_retention_removes_only_old_auto_backups_of_same_role(db_engine, tmp_path: Path, monkeypatch):
    _stub_archive(monkeypatch)
    root, directory = tmp_path / "root", tmp_path / "backup"
    directory.mkdir()
    old_auto = [f"marathon-backup-dev-2026{month:02d}01T000000Z-auto.mbak" for month in range(1, 5)]
    for name in old_auto:
        (directory / name).write_bytes(b"old")
    manual = directory / "marathon-backup-dev-20260101T000000Z-manual.mbak"
    foreign = directory / "marathon-backup-prod-20260101T000000Z-auto.mbak"
    manual.write_bytes(b"manual")
    foreign.write_bytes(b"foreign")

    result = _run_backup(db_engine, root, directory, trigger="auto", settings={"path": str(directory), "keep": 2})

    remaining = {path.name for path in directory.glob("*.mbak")}
    assert result["ok"] is True
    assert result["file"] in remaining
    assert old_auto[0] not in remaining and old_auto[1] not in remaining and old_auto[2] not in remaining
    assert old_auto[3] in remaining
    assert manual.name in remaining and foreign.name in remaining


def test_retention_failure_keeps_backup_successful(db_engine, tmp_path: Path, monkeypatch):
    _stub_archive(monkeypatch)
    root, directory = tmp_path / "root", tmp_path / "backup"
    directory.mkdir()
    old = directory / "marathon-backup-dev-20260101T000000Z-auto.mbak"
    old.write_bytes(b"old")
    original_unlink = Path.unlink

    def fail_old_backup(path, *args, **kwargs):
        if path == old:
            raise OSError("Datenträger nicht verfügbar")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_old_backup)
    result = _run_backup(db_engine, root, directory, trigger="auto", settings={"path": str(directory), "keep": 1})

    assert result["ok"] is True
    assert result["message"].endswith(" – alte Backups nicht gelöscht: Datenträger nicht verfügbar")
    assert old.exists()
    assert (directory / result["file"]).is_file()


def test_export_error_is_saved_and_cleans_partial_files(db_engine, tmp_path: Path, monkeypatch):
    root, directory = tmp_path / "root", tmp_path / "backup"
    directory.mkdir()
    work = directory / "work"
    work.mkdir()
    (work / "old").write_bytes(b"old")
    monkeypatch.setattr(backup, "export_database", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("kaputt")))

    result = _run_backup(db_engine, root, directory)

    assert result["ok"] is False
    assert result["message"] == "Backup fehlgeschlagen: kaputt"
    assert result["file"] is None and result["size"] is None
    assert backup.read_last_result(directory) == result
    assert not work.exists()
    assert not list(directory.glob("*.mbak.part"))


def test_export_timeout_is_reported_as_cancelled_export(db_engine, tmp_path: Path, monkeypatch):
    root, directory = tmp_path / "root", tmp_path / "backup"
    directory.mkdir()

    def wait_for_timeout(engine, path, should_stop):
        while not should_stop():
            time.sleep(0.002)
        return {"revision": "late"}

    monkeypatch.setattr(backup, "export_database", wait_for_timeout)
    result = _run_backup(db_engine, root, directory, export_timeout_s=1)

    assert result["ok"] is False
    assert result["message"] == "Backup fehlgeschlagen: Datenbank-Export nach 1 s abgebrochen"
    assert not (directory / "work").exists()
    assert not list(directory.glob("*.mbak.part"))


def test_runner_conflicts_are_checked_in_order(db_engine, tmp_path: Path):
    directory = tmp_path / "backup"
    runner, password_file = _make_runner(db_engine, directory, run=lambda *args, **kwargs: {})
    with runner._lock:
        runner._running = {"trigger": "auto", "started_at": "2026-12-06T10:00:00Z"}
        runner._restore_reserved = True

    _set_settings(db_engine, _configured_settings(directory, path=""))
    with pytest.raises(backup.BackupConflict, match="^Kein Backup-Ordner eingetragen$"):
        runner.request_run()
    _set_settings(db_engine, _configured_settings(directory))
    password_file.unlink()
    with pytest.raises(backup.BackupConflict, match="^Ein Backup läuft bereits$"):
        runner.request_run()
    with runner._lock:
        runner._running = None
    with pytest.raises(backup.BackupConflict, match="^Ein Backup wird gerade eingespielt$"):
        runner.request_run()
    assert runner.stop(timeout_s=0.1)


def test_runner_sets_running_immediately_and_rejects_second_run(db_engine, tmp_path: Path):
    entered, release = threading.Event(), threading.Event()
    result = {
        "trigger": "manual", "ok": True, "message": "Backup erstellt", "file": "done.mbak",
        "size": 1, "started_at": "2026-12-06T10:11:12Z", "finished_at": "2026-12-06T10:11:13Z",
    }

    def slow_run(*args, **kwargs):
        entered.set()
        release.wait(3)
        return result

    runner, _password_file = _make_runner(db_engine, tmp_path / "backup", run=slow_run)
    _start_runner(runner)
    started = time.monotonic()
    runner.request_run()
    assert time.monotonic() - started < 0.2
    assert runner.status()["running"] == {"trigger": "manual", "started_at": "2026-12-06T10:11:12Z"}
    assert entered.wait(2)
    with pytest.raises(backup.BackupConflict, match="^Ein Backup läuft bereits$"):
        runner.request_run()
    assert runner.reserve_restore() is False
    release.set()
    assert _wait_for(lambda: runner.status()["running"] is None)
    assert runner.status()["last_result"] == result
    assert runner.reserve_restore() is True
    with pytest.raises(backup.BackupConflict, match="^Ein Backup wird gerade eingespielt$"):
        runner.request_run()
    runner.release_restore()
    assert runner.stop(timeout_s=2)


def test_runner_schedules_automatic_backup_without_password(db_engine, tmp_path: Path):
    clock_value = [NOW]
    directory = tmp_path / "backup"
    settings = _configured_settings(
        directory, every=1, unit="days", start="2026-12-06T00:00:00Z"
    )
    _set_settings(db_engine, settings)
    password_file = tmp_path / "backup.pass"
    runner = backup.BackupRunner(
        lambda: db_engine, "dev", root=tmp_path, directory=directory, password_file=password_file,
        clock=lambda: clock_value[0], tz=timezone.utc, run=lambda *args, **kwargs: {},
    )
    _start_runner(runner)
    first = next_occurrence(datetime.fromisoformat(settings["start"].replace("Z", "+00:00")), 1, "days", NOW, timezone.utc)
    assert _wait_for(lambda: runner.status()["next_run_at"] == "2026-12-07T00:00:00Z")
    changed_start = "2026-12-05T00:00:00Z"
    settings["start"] = changed_start
    settings["every"] = 2
    _set_settings(db_engine, settings)
    clock_value[0] = NOW + timedelta(hours=1)
    runner.notify_settings_changed()
    expected = next_occurrence(datetime.fromisoformat(changed_start.replace("Z", "+00:00")), 2, "days", clock_value[0], timezone.utc)
    assert _wait_for(lambda: runner.status()["next_run_at"] == expected.strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert first.isoformat() == "2026-12-07T00:00:00+00:00"
    assert runner.stop(timeout_s=2)


def test_runner_skips_due_backup_while_restore_is_reserved(db_engine, tmp_path: Path):
    directory = tmp_path / "backup"
    due = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=3)
    settings = _configured_settings(
        directory, every=1, unit="days", start=due.strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    _set_settings(db_engine, settings)
    password_file = tmp_path / "backup.pass"
    password_file.write_text(PASSWORD, encoding="utf-8")
    calls = []
    runner = backup.BackupRunner(
        lambda: db_engine, "dev", root=tmp_path, directory=directory, password_file=password_file,
        clock=lambda: datetime.now(timezone.utc), tz=timezone.utc,
        run=lambda *args, **kwargs: calls.append(kwargs) or {},
    )
    assert runner.reserve_restore() is True
    runner._last_result = {"ok": True, "message": "unchanged"}
    runner.start()
    assert _wait_for(lambda: runner.status()["next_run_at"] == due.strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert _wait_for(lambda: runner.status()["next_run_at"] != due.strftime("%Y-%m-%dT%H:%M:%SZ"), timeout_s=8)
    assert calls == []
    assert runner.status()["last_result"] == {"ok": True, "message": "unchanged"}
    runner.release_restore()
    assert runner.stop(timeout_s=2)


def test_runner_stop_interrupts_blocked_writer_and_cleans_work(db_engine, tmp_path: Path, monkeypatch):
    entered = threading.Event()

    def fake_export(engine, path, should_stop):
        path.write_bytes(b"dump")
        return {"revision": "test-revision"}

    def blocked_writer(target, password, header, manifest, entries, *, should_stop, chunk_size):
        target.write(b"partial")
        entered.set()
        while not should_stop():
            time.sleep(0.005)
        return manifest

    monkeypatch.setattr(backup, "export_database", fake_export)
    monkeypatch.setattr(backup, "write_backup", blocked_writer)
    directory = tmp_path / "backup"
    _set_settings(db_engine, _configured_settings(directory))
    password_file = tmp_path / "backup.pass"
    password_file.write_text(PASSWORD, encoding="utf-8")
    runner = backup.BackupRunner(
        lambda: db_engine, "dev", root=tmp_path, directory=directory, password_file=password_file,
        clock=lambda: NOW, tz=timezone.utc, run=backup.run_backup,
    )
    _start_runner(runner)
    runner.request_run()
    assert entered.wait(3)
    started = time.monotonic()
    assert runner.stop(timeout_s=5) is True
    assert time.monotonic() - started <= 5
    result = runner.status()["last_result"]
    assert result["ok"] is False
    assert result["message"] == "Backup fehlgeschlagen: abgebrochen"
    assert not (directory / "work").exists()
    assert not list(directory.glob("*.mbak.part"))


def test_run_backup_uses_configured_path_and_keeps_state_local(db_engine, tmp_path: Path, monkeypatch):
    _stub_archive(monkeypatch)
    state_directory = tmp_path / ".data" / "backup"
    target_directory = tmp_path / "configured-backups"

    result = _run_backup(
        db_engine,
        tmp_path / "root",
        state_directory,
        settings={"path": str(target_directory), "keep": 14},
    )

    assert (target_directory / result["file"]).is_file()
    assert backup.read_last_result(state_directory) == result
    assert not (target_directory / "state.json").exists()
    assert not (state_directory / result["file"]).exists()


def test_request_run_loads_fresh_settings_before_runner_start(db_engine, tmp_path: Path):
    directory = tmp_path / "backup"
    runner, _password_file = _make_runner(db_engine, directory, run=lambda *args, **kwargs: {})

    runner.request_run()

    assert runner._thread is None
    assert runner.status()["running"] == {"trigger": "manual", "started_at": "2026-12-06T10:11:12Z"}
    assert runner.stop(timeout_s=0.1) is True
    assert runner.status()["running"] is None
    assert backup.read_last_result(directory)["message"] == "Backup fehlgeschlagen: abgebrochen"


@pytest.mark.parametrize("late_fails", [False, True])
def test_stop_publishes_cancelled_result_when_run_ignores_stop(db_engine, tmp_path: Path, late_fails: bool):
    entered, release = threading.Event(), threading.Event()

    def stubborn_run(*args, **kwargs):
        entered.set()
        release.wait(3)
        if late_fails:
            raise RuntimeError("später fehlgeschlagen")
        return {"trigger": "manual", "ok": True, "message": "später fertig", "file": None, "size": None,
                "started_at": "2026-12-06T10:11:12Z", "finished_at": "2026-12-06T10:11:13Z"}

    runner, _password_file = _make_runner(db_engine, tmp_path / "backup", run=stubborn_run)
    _start_runner(runner)
    runner.request_run()
    assert entered.wait(2)

    started = time.monotonic()
    assert runner.stop(timeout_s=0.2) is False
    assert time.monotonic() - started < 1
    assert runner.status()["running"] is None
    assert backup.read_last_result(tmp_path / "backup")["message"] == "Backup fehlgeschlagen: abgebrochen"

    release.set()
    assert _wait_for(lambda: runner._thread is not None and not runner._thread.is_alive())
    assert runner.status()["last_result"]["message"] == "Backup fehlgeschlagen: abgebrochen"
    assert backup.read_last_result(tmp_path / "backup")["message"] == "Backup fehlgeschlagen: abgebrochen"


def test_run_backup_without_configured_path_does_not_create_backup(db_engine, tmp_path: Path, monkeypatch):
    _stub_archive(monkeypatch)
    state_directory = tmp_path / "state"
    result = _run_backup(db_engine, tmp_path / "root", state_directory, settings={"path": "", "keep": 14})

    assert result["ok"] is False
    assert result["message"] == "Backup fehlgeschlagen: kein Backup-Ordner eingetragen"
    assert result["file"] is None and result["size"] is None
    assert backup.read_last_result(state_directory) == result
    assert not list(state_directory.glob("*.mbak*"))
    assert not (state_directory / "work").exists()


def test_microsoft365_file_is_archived_when_present_and_omitted_when_missing(db_engine, tmp_path: Path, monkeypatch):
    root = tmp_path / "root"
    microsoft365_file = root / ".data" / "microsoft365.json"
    microsoft365_file.parent.mkdir(parents=True)
    monkeypatch.setattr(server_config, "microsoft365_file", microsoft365_file, raising=False)
    microsoft365_module.generate_certificate(1)
    original_bytes = microsoft365_file.read_bytes()

    present_directory = tmp_path / "backups-present"
    present_result = _run_backup(db_engine, root, present_directory, password=None)
    present_staged = tmp_path / "restored-present"
    with (present_directory / present_result["file"]).open("rb") as source:
        present_manifest = extract_backup(source, "", present_staged)

    assert (present_staged / "files/microsoft365.json").read_bytes() == original_bytes
    assert "files/microsoft365.json" in {item["path"] for item in present_manifest["files"]}

    microsoft365_file.unlink()
    missing_directory = tmp_path / "backups-missing"
    missing_result = _run_backup(db_engine, root, missing_directory, password=None)
    missing_staged = tmp_path / "restored-missing"
    with (missing_directory / missing_result["file"]).open("rb") as source:
        missing_manifest = extract_backup(source, "", missing_staged)

    assert "files/microsoft365.json" not in {item["path"] for item in missing_manifest["files"]}
    assert not (missing_staged / "files/microsoft365.json").exists()
