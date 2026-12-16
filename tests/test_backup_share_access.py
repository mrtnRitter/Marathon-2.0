"""Test server-side share resolution for backup and restore without SMB access."""

# IMPORTS
import errno
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
from marathon.common.share_mount import ShareMountUnavailable
from marathon.server import backup, backup_settings, restore_prepare
from test_backup_service import NOW, PASSWORD, _run_backup, _stub_archive
from test_restore_prepare import backup_file, header, make_preparer, password, wait_for_exit, wait_until


# STATIC
backup_dir = r"\\srv\backup\marathon"
restore_file = r"\\srv\b\x.mbak"
read_timeout_s = 0.15


# FUNC
def _raise(error):
    def fail(*args, **kwargs):
        raise error

    return fail


@pytest.fixture
def blocking_resolver():
    events = []

    def resolve(engine, path, *, timeout_s, stop):
        events.append(stop)
        assert 0 < timeout_s <= read_timeout_s
        stop.wait(read_timeout_s + 2)
        raise ShareLoginFailed("srv", 995)

    return resolve, events


def test_backup_directory_probes_resolved_location(tmp_path, monkeypatch):
    engine = object()
    open_file = Path.open
    opened = []

    def resolve(actual_engine, path, *, timeout_s, stop):
        assert actual_engine is engine
        assert path == backup_dir
        assert timeout_s == 10.0
        assert not stop.is_set()
        return str(tmp_path)

    def observe_open(path, mode):
        assert path.parent == tmp_path
        assert path.name.startswith(".marathon-write-test-")
        stream = open_file(path, mode)
        opened.append(path.is_file())
        return stream

    monkeypatch.setattr(backup_settings, "server_share_path", resolve, raising=False)
    monkeypatch.setattr(Path, "open", observe_open)
    backup_settings.check_backup_dir(backup_dir, engine=engine)
    assert opened == [True]
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("error", "message"), [
    (ShareLoginDenied("srv"), "Backup-Ordner: kein Schreibzugriff auf"),
    (ShareMountUnavailable("srv", "Test"), "Backup-Ordner: kein Schreibzugriff auf"),
    (ShareLoginFailed("srv", 1460), "Backup-Ordner antwortet nicht:"),
    (ShareLoginFailed("srv", 995), "Backup-Ordner antwortet nicht:"),
])
def test_backup_directory_maps_share_errors(monkeypatch, error, message):
    monkeypatch.setattr(backup_settings, "server_share_path", _raise(error), raising=False)
    with pytest.raises(backup_settings.BackupSettingsError) as caught:
        backup_settings.check_backup_dir(backup_dir, engine=object())
    assert str(caught.value) == f"{message} {backup_dir}"


@pytest.mark.parametrize("error_number", [995, 1460])
def test_backup_directory_maps_windows_probe_timeout(monkeypatch, error_number):
    error = OSError(5, "test")
    error.winerror = error_number
    monkeypatch.setattr(backup_settings, "_write_test_file", _raise(error))
    with pytest.raises(backup_settings.BackupSettingsError) as caught:
        backup_settings.check_backup_dir(backup_dir)
    assert str(caught.value) == f"Backup-Ordner antwortet nicht: {backup_dir}"


def test_backup_directory_timeout_sets_stop(monkeypatch, blocking_resolver):
    resolve, events = blocking_resolver
    monkeypatch.setattr(backup_settings, "server_share_path", resolve, raising=False)
    started = time.monotonic()
    with pytest.raises(backup_settings.BackupSettingsError) as caught:
        backup_settings.check_backup_dir(backup_dir, timeout_s=read_timeout_s, engine=object())
    assert str(caught.value) == f"Backup-Ordner antwortet nicht: {backup_dir}"
    assert time.monotonic() - started <= read_timeout_s + 1
    assert len(events) == 1 and events[0].is_set()


def test_run_backup_writes_to_resolved_directory(tmp_path, monkeypatch):
    _stub_archive(monkeypatch)
    monkeypatch.setattr(backup, "_settings_bytes", lambda engine: b"{}")
    target = tmp_path / "mounted"

    def resolve(path):
        assert path == backup_dir
        return str(target)

    result = _run_backup(object(), tmp_path, tmp_path / "state", settings={"path": backup_dir}, resolve_path=resolve)
    assert result["ok"] is True
    assert (target / result["file"]).read_bytes() == b"backup-data"
    assert list(target.glob("*.part")) == []


@pytest.mark.parametrize(("stopped", "error_number"), [(False, 53), (True, 995)])
def test_run_backup_maps_resolver_failure(tmp_path, stopped, error_number):
    error = ShareLoginFailed("srv", error_number)
    state_dir = tmp_path / "state"
    result = _run_backup(
        object(), tmp_path, state_dir, settings={"path": backup_dir},
        resolve_path=_raise(error), should_stop=lambda: stopped,
    )
    expected = "abgebrochen" if stopped else str(error)
    assert result["ok"] is False
    assert result["message"] == f"Backup fehlgeschlagen: {expected}"
    assert PASSWORD not in result["message"]
    assert backup.read_last_result(state_dir) == result
    assert list(tmp_path.rglob("*.part")) == []


def test_runner_passes_stop_to_waiting_share_resolver(tmp_path, monkeypatch):
    engine = object()
    entered = threading.Event()
    calls = []

    def resolve(actual_engine, path, *, timeout_s, stop):
        calls.append((actual_engine, path, timeout_s, stop))
        entered.set()
        assert stop.wait(2)
        raise ShareLoginFailed("srv", 995)

    monkeypatch.setattr(backup, "server_share_path", resolve, raising=False)
    state_dir = tmp_path / "state"
    monkeypatch.setattr(backup, "export_database", _raise(AssertionError("unexpected export")))
    runner = backup.BackupRunner(lambda: engine, "dev", root=tmp_path, directory=state_dir)
    runner._running = {"trigger": "manual", "started_at": backup._utc_text(NOW)}
    path = str(tmp_path / "configured")
    thread = threading.Thread(target=runner._execute_run, args=("manual", NOW, {"path": path}, PASSWORD), daemon=True)
    thread.start()
    try:
        assert entered.wait(1)
    finally:
        runner._stop_event.set()
        thread.join(2)
    assert not thread.is_alive()
    assert calls == [(engine, path, 30, runner._stop_event)]
    assert backup.read_last_result(state_dir)["message"] == "Backup fehlgeschlagen: abgebrochen"


def test_restore_check_reads_header_at_resolved_path(tmp_path, monkeypatch):
    source = backup_file(tmp_path / "source.mbak")
    engine = object()
    preparer, _, _ = make_preparer(tmp_path, engine_provider=lambda: engine)

    def resolve(actual_engine, path, *, timeout_s, stop):
        assert actual_engine is engine
        assert path == restore_file
        assert 0 < timeout_s <= 10
        assert not stop.is_set()
        return str(source)

    monkeypatch.setattr(restore_prepare, "server_share_path", resolve, raising=False)
    assert preparer.check_file(restore_file) == {
        "encrypted": True, **{key: header[key] for key in ("role", "version", "created_at")},
    }


@pytest.mark.parametrize("error", [ShareLoginDenied("srv"), ShareLoginFailed("srv", 53)])
def test_restore_check_maps_share_error(tmp_path, monkeypatch, error):
    calls = []

    def resolve(engine, path, **kwargs):
        calls.append(path)
        raise error

    monkeypatch.setattr(restore_prepare, "server_share_path", resolve, raising=False)
    preparer, _, _ = make_preparer(tmp_path)
    with pytest.raises(restore_prepare.RestoreInputError) as caught:
        preparer.check_file(restore_file)
    assert calls == [restore_file]
    assert str(caught.value) == f"Backup-Datei nicht lesbar: {restore_file}"


def _start_restore(preparer):
    preparer.start(path=restore_file, password=password, restore_settings=True, restore_data=True,
                   use_password=False, requested_by="admin")


@pytest.mark.parametrize("start_restore", [False, True])
def test_restore_read_timeout_sets_stop(tmp_path, monkeypatch, blocking_resolver, start_restore):
    resolve, events = blocking_resolver
    monkeypatch.setattr(restore_prepare, "server_share_path", resolve, raising=False)
    preparer, runner, _ = make_preparer(tmp_path, read_timeout_s=read_timeout_s)
    started = time.monotonic()
    with pytest.raises(restore_prepare.RestoreInputError) as caught:
        if start_restore:
            _start_restore(preparer)
        else:
            preparer.check_file(restore_file)
    assert str(caught.value) == f"Backup-Datei nicht lesbar: {restore_file}"
    assert time.monotonic() - started <= read_timeout_s + 1
    assert len(events) == 1 and events[0].is_set()
    assert runner.releases == int(start_restore)


def test_restore_start_uses_resolved_archive_but_keeps_entered_path_in_state(tmp_path, monkeypatch):
    source = backup_file(tmp_path / "source.mbak")
    calls = []

    def resolve(engine, path, **kwargs):
        calls.append(path)
        return str(source)

    monkeypatch.setattr(restore_prepare, "server_share_path", resolve, raising=False)
    preparer, _, exits = make_preparer(tmp_path)
    _start_restore(preparer)
    wait_for_exit(preparer, exits)
    assert calls == [restore_file]
    assert (tmp_path / "restore" / "staged" / "db.dump").read_bytes() == b"db-content"
    state = json.loads((tmp_path / "restore" / "state.json").read_text(encoding="utf-8"))
    assert state["backup_file"] == restore_file


def test_restore_background_open_failure_reports_entered_path(tmp_path, monkeypatch):
    source = backup_file(tmp_path / "source.mbak")
    monkeypatch.setattr(restore_prepare, "server_share_path", lambda *args, **kwargs: str(source), raising=False)
    open_file = Path.open

    def fail_in_background(path, *args, **kwargs):
        if path == source and threading.current_thread().name == "marathon-restore-prepare":
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_in_background)
    preparer, _, exits = make_preparer(tmp_path)
    _start_restore(preparer)
    assert wait_until(lambda: preparer.status()["last_restore"] is not None)
    assert preparer.stop(timeout_s=1)
    message = preparer.status()["last_restore"]["message"]
    assert message == f"Einspielen fehlgeschlagen: {FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), restore_file)}"
    assert not exits


@pytest.mark.skipif(sys.platform != "linux", reason="Linux path normalization")
def test_normalize_backup_settings_accepts_unc_on_linux():
    settings = {**backup_settings.default_backup_settings(), "path": backup_dir}
    assert backup_settings.normalize_backup_settings(settings)["path"] == backup_dir
