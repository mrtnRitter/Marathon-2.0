"""Tests for the local update installer and automatic rollback."""

# IMPORTS
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import build
import marathon.updater as updater


# FIXTURES
def make_update(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "marathon" / "common").mkdir(parents=True)
    (root / "marathon" / "common" / "version.py").write_text('app_version = "1.2.3"\n', encoding="utf-8")
    (root / "run.py").write_text("old runner\n", encoding="utf-8")
    (root / "obsolete.txt").write_text("old app\n", encoding="utf-8")
    (root / "ui" / "node_modules").mkdir(parents=True)
    (root / "ui" / "node_modules" / "keep.txt").write_text("protected\n", encoding="utf-8")
    for protected in (".data", ".venv", ".tools", ".cert", ".build", ".git", ".monarch"):
        (root / protected).mkdir(exist_ok=True)
        (root / protected / "keep.txt").write_text(protected, encoding="utf-8")
    (root / ".venv" / "old.txt").write_text("old venv\n", encoding="utf-8")
    config = root / "config"
    config.mkdir()
    (config / "marathon.toml").write_text('[database]\nhost = "127.0.0.1"\nport = 5433\nname = "main_db"\nuser = "main_user"\n', encoding="utf-8")
    (config / "marathon.local.toml").write_text('[database]\nport = 5544\nname = "local_db"\nuser = "local_user"\n', encoding="utf-8")
    password = root / ".data" / "postgres.pass"
    password.write_text("test-password", encoding="utf-8")
    update_dir = root / ".data" / "update"
    staged = update_dir / "staged"
    (staged / "app" / "marathon").mkdir(parents=True)
    (staged / "app" / "marathon" / "new.py").write_text("new app\n", encoding="utf-8")
    (staged / "app" / "run.py").write_text("new runner\n", encoding="utf-8")
    (staged / "wheels").mkdir()
    (staged / "wheels" / "package.whl").write_bytes(b"wheel")
    files = []
    for path in sorted((staged / "app").rglob("*")) + sorted((staged / "wheels").rglob("*")):
        if path.is_file():
            relative = path.relative_to(staged).as_posix()
            contents = path.read_bytes()
            files.append({"path": relative, "size": len(contents), "sha256": hashlib.sha256(contents).hexdigest()})
    manifest = {"files": files}
    (staged / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    state = {"version": "2.3.4", "server_worker_status": "idle", "state": "installing"}
    (update_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return root, update_dir, staged


def fake_runner(
    calls, *, finish_code=0, export_code=0, export_error=None, import_code=0,
    import_error=None, finish_error=None,
):
    def runner(command, **kwargs):
        calls.append((list(command), kwargs.copy()))
        if command[1:4] == ["-m", "marathon.server.db", "export"]:
            if export_error:
                raise export_error
            Path(command[4]).write_bytes(b"database dump")
            return SimpleNamespace(returncode=export_code)
        if command[1:4] == ["-m", "marathon.server.db", "import"]:
            if import_error:
                raise import_error
            return SimpleNamespace(returncode=import_code)
        if "--update-finish" in command:
            if finish_error:
                raise finish_error
            return SimpleNamespace(returncode=finish_code)
        raise AssertionError(command)
    return runner


# TESTS
def test_apply_update_installs_and_preserves_protected_paths(tmp_path, monkeypatch, capsys):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)
    calls = []
    result = updater.apply_update(root, python="system-python", runner=fake_runner(calls))

    assert result["ok"] is True
    assert result["version"] == "2.3.4"
    assert result["server_worker_status"] == "idle"
    assert result["message"] == "Update auf 2.3.4 installiert"
    assert (root / "marathon" / "new.py").read_text(encoding="utf-8") == "new app\n"
    assert not (root / "obsolete.txt").exists()
    assert (root / ".venv" / "old.txt").read_text(encoding="utf-8") == "old venv\n"
    assert (root / "ui" / "node_modules" / "keep.txt").read_text(encoding="utf-8") == "protected\n"
    for protected in (".data", ".tools", ".cert", ".build", ".git", ".monarch"):
        assert (root / protected / "keep.txt").read_text(encoding="utf-8") == protected
    assert (root / "config" / "marathon.local.toml").is_file()
    assert json.loads((update_dir / "result.json").read_text(encoding="utf-8")) == result
    assert not staged.exists()
    assert not (update_dir / "state.json").exists()
    assert "Update auf 2.3.4 installiert" in capsys.readouterr().out
    assert "Update auf 2.3.4 installiert" in (update_dir / "update.log").read_text(encoding="utf-8")
    venv = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert calls[0][0] == [str(venv), "-m", "marathon.server.db", "export", str(update_dir / "backup" / "db.dump")]
    assert calls[0][1]["timeout"] == 900
    assert calls[0][1]["cwd"] == root
    assert "env" not in calls[0][1]
    assert calls[1][0] == ["system-python", "build.py", "--update-finish", "--wheels", str(staged / "wheels")]
    assert calls[1][1]["timeout"] == 1500
    assert calls[1][1]["cwd"] == root


def test_finish_failure_restores_app_venv_and_database(tmp_path, monkeypatch):
    root, update_dir, _ = make_update(tmp_path, monkeypatch)
    calls = []
    result = updater.apply_update(root, python="python", runner=fake_runner(calls, finish_code=1))

    assert result["ok"] is False
    assert result["message"] == "Update auf 2.3.4 fehlgeschlagen, Version 1.2.3 wiederhergestellt: build.py --update-finish fehlgeschlagen (Exit-Code 1)"
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert (root / ".venv" / "old.txt").read_text(encoding="utf-8") == "old venv\n"
    venv = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert calls[2][0] == [str(venv), "-m", "marathon.server.db", "import", str(update_dir / "backup" / "db.dump")]
    assert calls[2][1]["timeout"] == 900
    assert calls[2][1]["cwd"] == root
    assert not (update_dir / "state.json").exists()
    assert not (update_dir / "staged").exists()


def test_export_failure_skips_database_restore_and_keeps_program(tmp_path, monkeypatch):
    root, update_dir, _ = make_update(tmp_path, monkeypatch)
    calls = []
    runner = fake_runner(calls, export_code=7)
    result = updater.apply_update(root, python="python", runner=runner)

    assert result["ok"] is False
    assert result["message"] == "Update auf 2.3.4 fehlgeschlagen: Datenbank-Export fehlgeschlagen (Exit-Code 7)"
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert (root / ".venv" / "old.txt").read_text(encoding="utf-8") == "old venv\n"
    assert len(calls) == 1
    assert not any(command[1:4] == ["-m", "marathon.server.db", "import"] for command, _ in calls)
    assert not (update_dir / "state.json").exists()
    assert not (update_dir / "staged").exists()


def test_export_timeout_uses_database_command_name_and_skips_restore(tmp_path, monkeypatch):
    root, update_dir, _ = make_update(tmp_path, monkeypatch)
    calls = []
    timeout = subprocess.TimeoutExpired("export", 900)
    result = updater.apply_update(root, python="python", runner=fake_runner(calls, export_error=timeout))

    assert result["ok"] is False
    assert result["message"] == "Update auf 2.3.4 fehlgeschlagen: Zeitlimit überschritten: marathon.server.db export"
    assert len(calls) == 1
    assert not any(command[1:4] == ["-m", "marathon.server.db", "import"] for command, _ in calls)
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert not (update_dir / "staged").exists()


def test_manifest_hash_mismatch_fails_before_backup(tmp_path, monkeypatch):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)
    (staged / "app" / "marathon" / "new.py").write_text("tampered", encoding="utf-8")
    calls = []

    result = updater.apply_update(root, python="python", runner=fake_runner(calls))

    assert result["ok"] is False
    assert result["message"] == "Update auf 2.3.4 fehlgeschlagen: Update-Ablage beschädigt: app/marathon/new.py"
    assert (root / "obsolete.txt").is_file()
    assert not calls
    assert not (update_dir / "backup").exists()
    assert not (update_dir / "state.json").exists()
    assert not staged.exists()


def test_refuses_python_from_project_venv(tmp_path, monkeypatch):
    root, update_dir, _ = make_update(tmp_path, monkeypatch)
    monkeypatch.setattr(updater.sys, "prefix", str(root / ".venv"))
    calls = []

    result = updater.apply_update(root, python="python", runner=fake_runner(calls))

    assert result["ok"] is False
    assert result["message"] == "Update auf 2.3.4 fehlgeschlagen: run.py mit System-Python starten"
    assert not calls
    assert (root / "obsolete.txt").is_file()
    assert not (update_dir / "state.json").exists()


def test_finish_timeout_rolls_back(tmp_path, monkeypatch):
    root, update_dir, _ = make_update(tmp_path, monkeypatch)
    calls = []
    timeout = subprocess.TimeoutExpired("build.py", 1500)
    result = updater.apply_update(root, python="python", runner=fake_runner(calls, finish_error=timeout))

    assert result["ok"] is False
    assert "Zeitlimit" in result["message"]
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert calls[2][0][1:4] == ["-m", "marathon.server.db", "import"]
    assert not (update_dir / "state.json").exists()
    assert not (update_dir / "staged").exists()


def test_changed_run_py_adds_restart_notice(tmp_path, monkeypatch, capsys):
    root, _, _ = make_update(tmp_path, monkeypatch)
    calls = []

    updater.apply_update(root, python="python", runner=fake_runner(calls))

    assert "run.py wurde aktualisiert – bei Gelegenheit neu starten" in capsys.readouterr().out


def test_update_failure_always_writes_result_and_cleans_state_on_runner_exception(tmp_path, monkeypatch):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)

    def runner(command, **kwargs):
        raise RuntimeError("unexpected runner failure")

    result = updater.apply_update(root, python="python", runner=runner)

    assert result["ok"] is False
    assert (update_dir / "result.json").is_file()
    assert not staged.exists()
    assert not (update_dir / "state.json").exists()


def test_missing_state_or_staged_is_reported_and_cleaned(tmp_path, monkeypatch):
    for missing_name in ("state.json", "staged"):
        case_dir = tmp_path / missing_name
        case_dir.mkdir()
        root, update_dir, staged = make_update(case_dir, monkeypatch)
        missing_path = update_dir / missing_name if missing_name == "state.json" else staged
        if missing_path.is_dir():
            import shutil
            shutil.rmtree(missing_path)
        else:
            missing_path.unlink()
        result = updater.apply_update(root, python="python", runner=fake_runner([]))

        assert result["ok"] is False
        expected_version = "?" if missing_name == "state.json" else "2.3.4"
        assert result["message"] == f"Update auf {expected_version} fehlgeschlagen: Update-Ablage fehlt"
        assert (update_dir / "result.json").is_file()
        assert not staged.exists()
        assert not (update_dir / "state.json").exists()


def test_restore_failure_is_reported_at_the_end(tmp_path, monkeypatch):
    root, _, _ = make_update(tmp_path, monkeypatch)
    calls = []

    def runner(command, **kwargs):
        calls.append((list(command), kwargs.copy()))
        if command[1:4] == ["-m", "marathon.server.db", "export"]:
            Path(command[4]).write_bytes(b"dump")
            return SimpleNamespace(returncode=0)
        if command[1:4] == ["-m", "marathon.server.db", "import"]:
            return SimpleNamespace(returncode=2)
        if "--update-finish" in command:
            return SimpleNamespace(returncode=1)
        raise AssertionError(command)

    result = updater.apply_update(root, python="python", runner=runner)

    assert result["message"] == (
        "Update auf 2.3.4 fehlgeschlagen, Wiederherstellung von Version 1.2.3 fehlgeschlagen: "
        "build.py --update-finish fehlgeschlagen (Exit-Code 1); Datenbank-Import fehlgeschlagen (Exit-Code 2) "
        "– Sicherung unter .data/update/backup"
    )


def test_restore_skips_database_import_when_venv_restore_fails(tmp_path, monkeypatch):
    root = tmp_path / "project"
    backup = root / ".data" / "update" / "backup"
    (backup / "program").mkdir(parents=True)
    calls = []

    monkeypatch.setattr(updater, "_remove_unprotected", lambda *_args: None)
    monkeypatch.setattr(updater, "_copy_contents", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(updater, "_remove_path", lambda *_args: None)

    def fail_venv_restore(*_args, **_kwargs):
        raise OSError("venv restore failed")

    monkeypatch.setattr(updater.shutil, "copytree", fail_venv_restore)

    with pytest.raises(ValueError, match="venv restore failed"):
        updater._restore(
            root,
            backup,
            lambda command, **kwargs: calls.append(command) or SimpleNamespace(returncode=0),
            root / ".data" / "update",
            restore_runtime=True,
        )

    assert calls == []


def test_remove_readonly_retries_permission_error(tmp_path, monkeypatch):
    readonly_file = tmp_path / "readonly.txt"
    readonly_file.write_text("protected", encoding="utf-8")
    real_chmod = updater.os.chmod
    chmod_calls = []

    def tracked_chmod(path, mode):
        chmod_calls.append(Path(path))
        real_chmod(path, mode)

    monkeypatch.setattr(updater.os, "chmod", tracked_chmod)
    error = PermissionError("read-only")

    updater._remove_readonly(os.unlink, str(readonly_file), (PermissionError, error, None))

    assert chmod_calls == [readonly_file]
    assert not readonly_file.exists()


def test_remove_path_retries_readonly_file(tmp_path, monkeypatch):
    readonly_file = tmp_path / "readonly.txt"
    readonly_file.write_text("protected", encoding="utf-8")
    real_unlink = Path.unlink
    real_chmod = updater.os.chmod
    writable = False

    def guarded_unlink(path, *args, **kwargs):
        if path == readonly_file and not writable:
            raise PermissionError("read-only")
        return real_unlink(path, *args, **kwargs)

    def tracked_chmod(path, mode):
        nonlocal writable
        writable = True
        real_chmod(path, mode)

    monkeypatch.setattr(Path, "unlink", guarded_unlink)
    monkeypatch.setattr(updater.os, "chmod", tracked_chmod)

    updater._remove_path(readonly_file)

    assert writable
    assert not readonly_file.exists()


def test_remove_unprotected_preserves_case_variants_of_protected_paths(tmp_path):
    (tmp_path / "UI" / "Node_Modules").mkdir(parents=True)
    (tmp_path / "UI" / "Node_Modules" / "keep.txt").write_text("protected", encoding="utf-8")
    local_config = tmp_path / "CONFIG" / "MARATHON.LOCAL.TOML"
    local_config.parent.mkdir()
    local_config.write_text("protected", encoding="utf-8")

    updater._remove_unprotected(tmp_path)

    assert (tmp_path / "UI" / "Node_Modules" / "keep.txt").read_text(encoding="utf-8") == "protected"
    assert local_config.read_text(encoding="utf-8") == "protected"


def test_venv_backup_failure_does_not_restore_or_change_program(tmp_path, monkeypatch):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)
    calls = []

    def fail_restore(*args, **kwargs):
        raise AssertionError("a failed backup must not trigger restoration")

    def fail_program_removal(*args, **kwargs):
        raise AssertionError("a failed backup must not remove the program")

    monkeypatch.setattr(updater, "_restore", fail_restore)
    monkeypatch.setattr(updater, "_remove_unprotected", fail_program_removal)
    real_copytree = updater.shutil.copytree

    def fail_venv_backup(source, destination, *args, **kwargs):
        if Path(source) == root / ".venv":
            raise OSError("venv backup failed")
        return real_copytree(source, destination, *args, **kwargs)

    monkeypatch.setattr(updater.shutil, "copytree", fail_venv_backup)
    result = updater.apply_update(root, python="python", runner=fake_runner(calls))

    assert result["message"] == "Update auf 2.3.4 fehlgeschlagen: venv backup failed"
    assert "wiederhergestellt" not in result["message"]
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert (root / ".venv" / "old.txt").read_text(encoding="utf-8") == "old venv\n"
    assert not calls
    assert not staged.exists()
    assert not (update_dir / "state.json").exists()


def test_step3_failure_restores_only_program_stand(tmp_path, monkeypatch):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)
    calls = []
    real_copy_contents = updater._copy_contents

    def fail_staged_copy(source, destination, relative=Path(), *, filter_protected=True):
        if Path(source) == staged / "app":
            raise OSError("program copy failed")
        return real_copy_contents(source, destination, relative, filter_protected=filter_protected)

    monkeypatch.setattr(updater, "_copy_contents", fail_staged_copy)
    result = updater.apply_update(root, python="python", runner=fake_runner(calls))

    assert result["message"] == (
        "Update auf 2.3.4 fehlgeschlagen, Version 1.2.3 wiederhergestellt: program copy failed"
    )
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert (root / ".venv" / "old.txt").read_text(encoding="utf-8") == "old venv\n"
    assert len(calls) == 1
    assert calls[0][0][1:4] == ["-m", "marathon.server.db", "export"]
    assert not any(command[1:4] == ["-m", "marathon.server.db", "import"] for command, _ in calls)
    assert not staged.exists()
    assert not (update_dir / "state.json").exists()


def test_result_write_failure_keeps_state_and_returns_main_failure(tmp_path, monkeypatch, capsys):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)
    original_apply_update = updater.apply_update

    def apply_fixture_update():
        return original_apply_update(root, python="python", runner=fake_runner([]))

    def fail_result_write(*args, **kwargs):
        raise PermissionError("read-only result")

    monkeypatch.setattr(updater, "apply_update", apply_fixture_update)
    monkeypatch.setattr(updater, "_atomic_json", fail_result_write)

    assert updater.main() == 1
    assert "Ergebnis konnte nicht gespeichert werden: read-only result" in capsys.readouterr().out
    assert not staged.exists()
    assert (update_dir / "state.json").is_file()
    assert not (update_dir / "result.json").exists()


def test_staged_client_is_validated_but_not_installed(tmp_path, monkeypatch):
    root, _, staged = make_update(tmp_path, monkeypatch)
    client_dir = staged / 'client'
    client_dir.mkdir()
    (client_dir / 'MarathonWorker.exe').write_bytes(b'client exe')
    (client_dir / 'client.json').write_text('{}', encoding='utf-8')
    manifest = json.loads((staged / 'manifest.json').read_text(encoding='utf-8'))
    for path in sorted(client_dir.iterdir()):
        contents = path.read_bytes()
        manifest['files'].append({
            'path': f'client/{path.name}', 'size': len(contents),
            'sha256': hashlib.sha256(contents).hexdigest(),
        })
    manifest['files'].sort(key=lambda record: record['path'])
    (staged / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

    assert len(updater._load_manifest(staged)) == 5
    result = updater.apply_update(root, python='python', runner=fake_runner([]))

    assert result['ok'] is True
    assert not (root / 'client').exists()


@pytest.mark.parametrize(
    ('mutate', 'expected'),
    [
        ('hash', 'Update-Ablage beschädigt: client/MarathonWorker.exe'),
        ('unknown', 'Update-Ablage beschädigt: client/extra.bin'),
    ],
)
def test_staged_client_integrity_and_paths_are_checked(tmp_path, monkeypatch, mutate, expected):
    _, _, staged = make_update(tmp_path, monkeypatch)
    client_dir = staged / 'client'
    client_dir.mkdir()
    exe = client_dir / 'MarathonWorker.exe'
    config = client_dir / 'client.json'
    exe.write_bytes(b'client exe')
    config.write_text('{}', encoding='utf-8')
    manifest = json.loads((staged / 'manifest.json').read_text(encoding='utf-8'))
    for path in (exe, config):
        contents = path.read_bytes()
        manifest['files'].append({
            'path': f'client/{path.name}', 'size': len(contents),
            'sha256': hashlib.sha256(contents).hexdigest(),
        })
    manifest['files'].sort(key=lambda record: record['path'])
    (staged / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    if mutate == 'hash':
        exe.write_bytes(b'changed')
    else:
        (client_dir / 'extra.bin').write_bytes(b'extra')

    with pytest.raises(ValueError, match='^' + expected.replace('/', r'\/') + '$'):
        updater._load_manifest(staged)


def test_staged_client_requires_both_manifest_paths(tmp_path, monkeypatch):
    _, _, staged = make_update(tmp_path, monkeypatch)
    client_dir = staged / 'client'
    client_dir.mkdir()
    exe = client_dir / 'MarathonWorker.exe'
    exe.write_bytes(b'client exe')
    manifest = json.loads((staged / 'manifest.json').read_text(encoding='utf-8'))
    manifest['files'].append({
        'path': 'client/MarathonWorker.exe', 'size': len(exe.read_bytes()),
        'sha256': hashlib.sha256(exe.read_bytes()).hexdigest(),
    })
    manifest['files'].sort(key=lambda record: record['path'])
    (staged / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

    with pytest.raises(ValueError, match=r'^Update-Ablage beschädigt: client/client\.json$'):
        updater._load_manifest(staged)


def test_staged_client_directory_must_not_be_a_symlink(tmp_path, monkeypatch):
    _, _, staged = make_update(tmp_path, monkeypatch)
    outside = tmp_path / 'outside-client'
    outside.mkdir()
    try:
        (staged / 'client').symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f'cannot create directory symlink: {error}')

    with pytest.raises(ValueError, match='^Update-Ablage beschädigt: client$'):
        updater._load_manifest(staged)

def _add_staged_records(staged, contents_by_path, *, version=None):
    manifest_path = staged / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if version is not None:
        manifest["version"] = version
    for relative, contents in contents_by_path.items():
        path = staged.joinpath(*Path(relative).parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        manifest["files"].append({
            "path": relative,
            "size": len(contents),
            "sha256": hashlib.sha256(contents).hexdigest(),
        })
    manifest["files"].sort(key=lambda record: record["path"])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_staged_client_tools_runtime_is_integrity_checked(tmp_path, monkeypatch):
    _, _, staged = make_update(tmp_path, monkeypatch)
    _add_staged_records(staged, {
        "client/MarathonWorker.exe": b"client executable",
        "client/client.json": b"{}",
        "client-tools/marathon-runtime/runtime.json": b'{"version":"2.3.4"}',
        "client-tools/marathon-runtime/python/python.exe": b"embedded python",
    })

    assert len(updater._load_manifest(staged)) == 7
    runtime_python = staged / "client-tools" / "marathon-runtime" / "python" / "python.exe"
    runtime_python.write_bytes(b"tampered")

    with pytest.raises(ValueError, match=r"^Update-Ablage beschädigt: client-tools/marathon-runtime/python/python\.exe$"):
        updater._load_manifest(staged)


def test_update_finish_rejects_damaged_runtime_and_rolls_back(tmp_path, monkeypatch):
    root, update_dir, staged = make_update(tmp_path, monkeypatch)
    _add_staged_records(staged, {
        "client/MarathonWorker.exe": b"client executable",
        "client/client.json": b"{}",
        "client-tools/marathon-runtime/runtime.json": b'{"version":"1.2.3"}',
    }, version="2.3.4")
    installed_runtime = root / ".data" / "client-tools" / "marathon-runtime"
    installed_runtime.mkdir(parents=True)
    (installed_runtime / "runtime.json").write_text('{"version":"1.2.3"}\n', encoding="utf-8")
    runtime_errors = []
    published = []
    monkeypatch.setattr(build, "publish_runtime", lambda source: published.append(Path(source)))
    calls = []

    def runner(command, **kwargs):
        calls.append((list(command), kwargs.copy()))
        if command[1:4] == ["-m", "marathon.server.db", "export"]:
            Path(command[4]).write_bytes(b"database dump")
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[1:4] == ["-m", "marathon.server.db", "import"]:
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if "--update-finish" in command:
            wheels_dir = Path(command[command.index("--wheels") + 1])
            try:
                build.update_finish(wheels_dir)
            except build.BuildError as error:
                runtime_errors.append(str(error))
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="")
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        raise AssertionError(command)

    result = updater.apply_update(root, python="system-python", runner=runner)

    assert runtime_errors == ["Laufzeit im Update-Paket ist beschädigt"]
    assert published == []
    assert (installed_runtime / "runtime.json").read_text(encoding="utf-8") == '{"version":"1.2.3"}\n'
    assert result["ok"] is False
    assert result["message"].startswith(
        "Update auf 2.3.4 fehlgeschlagen, Version 1.2.3 wiederhergestellt: "
    )
    assert (root / "obsolete.txt").read_text(encoding="utf-8") == "old app\n"
    assert not (root / "marathon" / "new.py").exists()
    assert (root / ".venv" / "old.txt").read_text(encoding="utf-8") == "old venv\n"
    assert any(command[1:4] == ["-m", "marathon.server.db", "import"] for command, _ in calls)
    assert not staged.exists()
    assert (update_dir / "result.json").is_file()

