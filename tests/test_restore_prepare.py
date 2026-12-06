"""Tests for preparing a staged backup restore."""

# IMPORTS
import os
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from marathon.backup_archive import write_backup
from marathon.server.restore_prepare import RestoreConflict, RestoreInputError, RestorePreparer, recover_on_start


# STATIC
password = "correct horse battery staple"
header = {
    "version": "2.0.0",
    "role": "prod",
    "created_at": "2026-12-06T12:00:00Z",
    "trigger": "manual",
}
manifest = {**header, "schema": "test", "prod_root_ca": None}


# FUNC
class BackupRunnerFake:
    def __init__(self, can_reserve: bool = True) -> None:
        self.can_reserve = can_reserve
        self.reservations = 0
        self.releases = 0

    def reserve_restore(self) -> bool:
        self.reservations += 1
        return self.can_reserve

    def release_restore(self) -> None:
        self.releases += 1

    def status(self) -> dict:
        return {"running": None}


def backup_file(path: Path, *, version: str = "2.0.0", role: str = "prod", entries=None) -> Path:
    backup_manifest = {**manifest, "version": version, "role": role}
    backup_header = {**header, "version": version, "role": role}
    if entries is None:
        entries = [("db.dump", b"db-content"), ("settings.json", b'{"from_backup": true}')]
    with path.open("wb") as stream:
        write_backup(stream, password, backup_header, backup_manifest, entries, chunk_size=128)
    return path


def wait_until(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def make_preparer(tmp_path: Path, *, runner=None, engine_provider=lambda: None, **kwargs):
    exits = []
    backup_runner = runner or BackupRunnerFake()
    preparer = RestorePreparer(
        engine_provider, "prod", backup_runner, lambda: exits.append("exit"),
        directory=tmp_path / "restore", update_dir=tmp_path / "update", **kwargs,
    )
    return preparer, backup_runner, exits


def assert_rejected_without_changes(preparer, runner, path, expected, **overrides):
    args = {
        "path": str(path), "password": password, "restore_settings": True,
        "restore_data": True, "use_password": False, "requested_by": "admin",
    }
    args.update(overrides)
    with pytest.raises((RestoreConflict, RestoreInputError), match=expected):
        preparer.start(**args)
    assert runner.releases == 1
    assert preparer.status() == {"restore": None, "last_restore": None}


def wait_for_exit(preparer, exits):
    assert wait_until(lambda: len(exits) == 1)
    assert preparer.stop(timeout_s=1)


# TESTS
def test_start_conflicts_release_reservation_in_required_order(tmp_path):
    source = backup_file(tmp_path / "backup.mbak")

    runner = BackupRunnerFake(can_reserve=False)
    preparer, _, _ = make_preparer(tmp_path / "busy-backup", runner=runner)
    with pytest.raises(RestoreConflict, match="Ein Backup läuft gerade – bitte warten"):
        preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                       use_password=False, requested_by="admin")
    assert runner.releases == 0

    runner = BackupRunnerFake()
    preparer, _, _ = make_preparer(tmp_path / "busy-restore", runner=runner)
    preparer._directory.mkdir(parents=True)
    (preparer._directory / "state.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RestoreConflict, match="Ein Backup wird gerade eingespielt"):
        preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                       use_password=False, requested_by="admin")
    assert runner.reservations == 0

    runner = BackupRunnerFake()
    preparer, _, _ = make_preparer(tmp_path / "busy-update", runner=runner)
    preparer._update_dir.mkdir(parents=True)
    (preparer._update_dir / "state.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RestoreConflict, match="Ein Update läuft gerade"):
        preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                       use_password=False, requested_by="admin")
    assert runner.releases == 1


def test_start_requires_at_least_one_restore_part(tmp_path):
    source = backup_file(tmp_path / "backup.mbak")
    preparer, runner, _ = make_preparer(tmp_path)
    assert_rejected_without_changes(preparer, runner, source, "Bitte „Einstellungen“ oder „Daten“ wählen",
                                    restore_settings=False, restore_data=False)


@pytest.mark.parametrize("case, expected", [
    ("missing", "Backup-Datei nicht lesbar:"),
    ("role", "Backup stammt von einem Dev-Server, dieser Server ist Prod"),
    ("version", "Backup stammt aus Version 2.0.1 – zuerst ein Update auf 2.0.1 oder neuer einspielen"),
    ("password", "Passwort falsch oder Backup beschädigt"),
    ("header", "Keine Marathon-Backup-Datei"),
])
def test_start_input_checks_release_reservation(tmp_path, case, expected):
    source = tmp_path / "backup.mbak"
    supplied_password = password
    if case == "role":
        backup_file(source, role="dev")
    elif case == "version":
        backup_file(source, version="2.0.1")
    elif case == "password":
        backup_file(source)
        supplied_password = "incorrect password"
    elif case == "header":
        source.write_bytes(b"not a backup")
    else:
        source = tmp_path / "missing.mbak"
    preparer, runner, _ = make_preparer(tmp_path)
    assert_rejected_without_changes(preparer, runner, source, expected, password=supplied_password)


@pytest.mark.parametrize("operation", ["read_header", "check_password"])
def test_start_read_timeout_is_bounded(tmp_path, monkeypatch, operation):
    import marathon.server.restore_prepare as restore_prepare

    source = backup_file(tmp_path / "backup.mbak")
    entered = threading.Event()
    release = threading.Event()

    def blocked_reader(stream, *args):
        entered.set()
        release.wait(2)
        raise OSError("late read")

    monkeypatch.setattr(restore_prepare, operation, blocked_reader)
    preparer, runner, _ = make_preparer(tmp_path, read_timeout_s=0.05)
    started = time.monotonic()
    assert_rejected_without_changes(preparer, runner, source, "Backup-Datei nicht lesbar:")
    assert entered.is_set()
    assert time.monotonic() - started < 2
    release.set()


def test_start_uses_one_total_read_timeout(tmp_path, monkeypatch):
    import marathon.server.restore_prepare as restore_prepare

    source = backup_file(tmp_path / "backup.mbak")

    def delayed_header(stream):
        time.sleep(0.1)
        return header

    def delayed_password(stream, supplied_password):
        time.sleep(0.1)
        return header

    monkeypatch.setattr(restore_prepare, "read_header", delayed_header)
    monkeypatch.setattr(restore_prepare, "check_password", delayed_password)
    preparer, runner, _ = make_preparer(tmp_path, read_timeout_s=0.15)
    started = time.monotonic()
    try:
        with pytest.raises(RestoreInputError, match="Backup-Datei nicht lesbar:"):
            preparer.start(
                path=str(source), password=password, restore_settings=True, restore_data=True,
                use_password=False, requested_by="admin",
            )
        assert time.monotonic() - started < 0.2
        assert runner.releases == 1
    finally:
        preparer.stop(timeout_s=1)


def test_prepare_rejects_archive_path_traversal(tmp_path, monkeypatch):
    import marathon.backup_archive as backup_archive

    source = tmp_path / "traversal.mbak"
    with monkeypatch.context() as context:
        context.setattr(backup_archive, "_validate_entry_name", lambda name: name)
        with source.open("wb") as stream:
            write_backup(stream, password, header, manifest, [("../escape", b"outside")])

    preparer, runner, _ = make_preparer(tmp_path)
    preparer.start(
        path=str(source), password=password, restore_settings=True, restore_data=True,
        use_password=False, requested_by="admin",
    )
    try:
        assert wait_until(lambda: preparer.status()["last_restore"] is not None)
        result = json.loads((preparer._directory / "result.json").read_text(encoding="utf-8"))
        assert result["message"].startswith("Einspielen fehlgeschlagen: Backup ist beschädigt")
        assert not (tmp_path / "restore" / "escape").exists()
        assert not (preparer._directory / "staged.part").exists()
        assert runner.releases == 1
    finally:
        preparer.stop(timeout_s=1)


def test_successful_preparation_for_each_selection(tmp_path, db_engine):
    source = backup_file(tmp_path / "backup.mbak")
    cases = [
        (True, False, {"from_backup": True}, True),
        (False, True, {"current": "value"}, True),
        (True, True, None, False),
    ]
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO settings (key, value) VALUES ('current', '\"value\"'::jsonb)"))
    for index, (restore_settings, restore_data, expected_settings, use_password) in enumerate(cases):
        case_dir = tmp_path / str(index)
        preparer, runner, exits = make_preparer(case_dir, engine_provider=lambda: db_engine)
        preparer.start(path=str(source), password=password, restore_settings=restore_settings,
                       restore_data=restore_data, use_password=use_password, requested_by="admin@example.test")
        wait_for_exit(preparer, exits)
        staged = preparer._directory / "staged"
        assert (staged / "manifest.json").is_file()
        assert (staged / "db.dump").read_bytes() == b"db-content"
        assert (staged / "settings.json").read_bytes() == b'{"from_backup": true}'
        apply_settings = staged / "apply_settings.json"
        if expected_settings is None:
            assert not apply_settings.exists()
        else:
            assert json.loads(apply_settings.read_text(encoding="utf-8")) == expected_settings
        pass_file = staged / "backup.pass"
        assert pass_file.exists() is use_password
        if use_password:
            assert pass_file.read_bytes() == password.encode("utf-8")
            if os.name != "nt":
                assert pass_file.stat().st_mode & 0o777 == 0o600
        state = json.loads((preparer._directory / "state.json").read_text(encoding="utf-8"))
        assert state == {
            "state": "restarting", "restore_settings": restore_settings, "restore_data": restore_data,
            "backup_file": str(source), "backup_version": "2.0.0",
            "backup_created_at": "2026-12-06T12:00:00Z", "requested_by": "admin@example.test",
            "requested_at": state["requested_at"],
        }
        assert state["requested_at"].endswith("Z")
        assert runner.releases == 0
        assert exits == ["exit"]


def test_prepare_failure_writes_result_and_releases_reservation(tmp_path, monkeypatch):
    source = backup_file(tmp_path / "backup.mbak")
    raw = bytearray(source.read_bytes())
    header_end = raw.index(b"\n", len(b"MARATHON-BACKUP 1\n")) + 1
    first_size = int.from_bytes(raw[header_end:header_end + 4], "big")
    second_prefix = header_end + 4 + first_size
    raw[second_prefix + 4] ^= 0x01
    source.write_bytes(raw)
    preparer, runner, _ = make_preparer(tmp_path)
    preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                   use_password=False, requested_by="admin")
    assert wait_until(lambda: preparer.status()["last_restore"] is not None)
    result = json.loads((preparer._directory / "result.json").read_text(encoding="utf-8"))
    assert result["ok"] is False
    assert result["message"].startswith("Einspielen fehlgeschlagen: Backup ist beschädigt")
    assert result["finished_at"].endswith("Z")
    assert not (preparer._directory / "staged.part").exists()
    assert runner.releases == 1
    assert preparer.status()["restore"] is None


def test_stop_after_extract_prevents_staging_and_restart(tmp_path, monkeypatch):
    import marathon.server.restore_prepare as restore_prepare

    source = backup_file(tmp_path / "backup.mbak")
    preparer, runner, exits = make_preparer(tmp_path)
    replace_calls = []
    original_replace = Path.replace

    def extract_then_stop(stream, supplied_password, target, *, should_stop):
        target.mkdir(parents=True, exist_ok=True)
        preparer._stop_event.set()
        return manifest

    def track_staging_replace(path, target):
        if path == preparer._directory / "staged.part":
            replace_calls.append(target)
        return original_replace(path, target)

    monkeypatch.setattr(restore_prepare, "extract_backup", extract_then_stop)
    monkeypatch.setattr(Path, "replace", track_staging_replace)
    preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                   use_password=False, requested_by="admin")
    try:
        assert wait_until(lambda: preparer.status()["last_restore"] is not None)
        result = json.loads((preparer._directory / "result.json").read_text(encoding="utf-8"))
        assert result["message"] == "Einspielen fehlgeschlagen: abgebrochen"
        assert not (preparer._directory / "state.json").exists()
        assert not (preparer._directory / "staged.part").exists()
        assert not (preparer._directory / "staged").exists()
        assert replace_calls == []
        assert exits == []
        assert runner.releases == 1
    finally:
        preparer.stop(timeout_s=1)


def test_stop_before_state_write_aborts_preparation(tmp_path, monkeypatch):
    import marathon.server.restore_prepare as restore_prepare

    source = backup_file(tmp_path / "backup.mbak")
    preparer, runner, exits = make_preparer(tmp_path)
    write_password = restore_prepare._write_password

    def write_password_then_stop(path, supplied_password):
        write_password(path, supplied_password)
        preparer._stop_event.set()

    monkeypatch.setattr(restore_prepare, "_write_password", write_password_then_stop)
    preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                   use_password=True, requested_by="admin")
    try:
        assert wait_until(lambda: preparer.status()["last_restore"] is not None)
        result = json.loads((preparer._directory / "result.json").read_text(encoding="utf-8"))
        assert result["message"] == "Einspielen fehlgeschlagen: abgebrochen"
        assert not (preparer._directory / "state.json").exists()
        assert not (preparer._directory / "staged.part").exists()
        assert not (preparer._directory / "staged").exists()
        assert exits == []
        assert runner.releases == 1
    finally:
        preparer.stop(timeout_s=1)


def test_stop_during_extract_is_bounded_and_recorded(tmp_path, monkeypatch):
    import marathon.server.restore_prepare as restore_prepare

    source = backup_file(tmp_path / "backup.mbak")
    entered = threading.Event()

    def wait_for_stop(stream, supplied_password, target, *, should_stop):
        entered.set()
        deadline = time.monotonic() + 2
        while not should_stop() and time.monotonic() < deadline:
            time.sleep(0.005)
        if should_stop():
            from marathon.backup_archive import BackupStopped
            raise BackupStopped("stopped")
        raise AssertionError("stop was not requested")

    monkeypatch.setattr(restore_prepare, "extract_backup", wait_for_stop)
    preparer, runner, _ = make_preparer(tmp_path)
    preparer.start(path=str(source), password=password, restore_settings=True, restore_data=True,
                   use_password=False, requested_by="admin")
    assert entered.wait(1)
    assert preparer.status()["restore"]["state"] == "preparing"
    started = time.monotonic()
    assert preparer.stop(timeout_s=1)
    assert time.monotonic() - started <= 1.5
    assert runner.releases == 1
    assert preparer.status()["last_restore"]["message"] == "Einspielen fehlgeschlagen: abgebrochen"


def test_status_memory_state_disk_state_and_last_result(tmp_path):
    preparer, _, _ = make_preparer(tmp_path)
    assert preparer.status() == {"restore": None, "last_restore": None}
    preparer._directory.mkdir(parents=True)
    (preparer._directory / "state.json").write_text(
        json.dumps({"state": "restarting", "requested_at": "2026-12-06T12:00:00Z"}), encoding="utf-8"
    )
    assert preparer.status()["restore"] == {"state": "restarting", "requested_at": "2026-12-06T12:00:00Z"}
    (preparer._directory / "result.json").write_text(
        json.dumps({"ok": True, "message": "done", "finished_at": "2026-12-06T12:01:00Z"}), encoding="utf-8"
    )
    assert preparer.status()["last_restore"] == {
        "ok": True, "message": "done", "finished_at": "2026-12-06T12:01:00Z"
    }


def test_recover_on_start_handles_pending_restore_and_settings(db_engine, tmp_path):
    directory = tmp_path / "restore"
    staged = directory / "staged"
    staged.mkdir(parents=True)
    (staged / "marker").write_text("staged", encoding="utf-8")
    (directory / "state.json").write_text("{}", encoding="utf-8")
    recover_on_start(db_engine, directory, datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc))
    assert not staged.exists()
    assert not (directory / "state.json").exists()
    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    assert result == {"ok": False, "message": "Einspielen wurde nicht ausgeführt", "finished_at": "2026-12-06T12:00:00Z"}

    completed = directory / "result.json"
    staged.mkdir()
    (staged / "marker").write_text("staged", encoding="utf-8")
    (directory / "state.json").write_text(
        json.dumps({"state": "restarting", "requested_at": "2026-12-06T12:01:00Z"}),
        encoding="utf-8",
    )
    completed.write_text(
        json.dumps({"ok": True, "message": "already completed", "finished_at": "2026-12-06T12:02:00Z"}),
        encoding="utf-8",
    )
    recover_on_start(db_engine, directory, datetime(2026, 12, 6, 12, 3, tzinfo=timezone.utc))
    assert json.loads(completed.read_text(encoding="utf-8")) == {
        "ok": True, "message": "already completed", "finished_at": "2026-12-06T12:02:00Z"
    }
    assert not staged.exists()
    assert not (directory / "state.json").exists()

    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO settings (key, value) VALUES ('old', '1'::jsonb), ('keep', '2'::jsonb)"))
    apply_settings = directory / "apply_settings.json"
    apply_settings.write_text('{"new": {"enabled": true}, "count": 4}', encoding="utf-8")
    recover_on_start(db_engine, directory, datetime(2026, 12, 6, 12, 1, tzinfo=timezone.utc))
    with db_engine.connect() as connection:
        rows = dict(connection.execute(text("SELECT key, value FROM settings")).all())
    assert rows == {"new": {"enabled": True}, "count": 4}
    assert not apply_settings.exists()


def test_recover_on_start_discards_invalid_settings_without_changing_table(db_engine, tmp_path, caplog):
    directory = tmp_path / "restore"
    directory.mkdir()
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO settings (key, value) VALUES ('keep', '2'::jsonb)"))
    apply_settings = directory / "apply_settings.json"
    apply_settings.write_text("[]", encoding="utf-8")
    recover_on_start(db_engine, directory, datetime(2026, 12, 6, tzinfo=timezone.utc))
    with db_engine.connect() as connection:
        rows = dict(connection.execute(text("SELECT key, value FROM settings")).all())
    assert rows == {"keep": 2}
    assert not apply_settings.exists()
    assert caplog.records
