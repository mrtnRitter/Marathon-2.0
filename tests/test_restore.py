"""Tests for applying staged Marathon backups."""

# IMPORTS
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

import marathon.restore as restore
from marathon.server import config as server_config, microsoft365 as microsoft365_module


# FUNC
def _write_manifest(staged: Path, paths: list[str]) -> None:
    records = []
    for relative in paths:
        path = staged / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(relative.encode())
        data = path.read_bytes()
        records.append({"path": relative, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {"files": records}
    (staged / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _setup_restore(tmp_path: Path, *, settings: bool, data: bool) -> tuple[Path, list[list[str]]]:
    root = tmp_path
    restore_dir = root / ".data" / "restore"
    staged = restore_dir / "staged"
    staged.mkdir(parents=True)
    paths = []
    if data:
        paths.append("db.dump")
    if settings:
        paths.extend([
            "files/local.toml", "files/cert/caddy/Caddyfile", "files/client/client.json",
            "files/signing/package_ed25519.pem", "files/prod-root.crt",
        ])
        (staged / "apply_settings.json").write_text('{"values": []}', encoding="utf-8")
    (staged / "backup.pass").write_text("safe-test-secret", encoding="utf-8")
    _write_manifest(staged, paths)
    (restore_dir / "state.json").write_text(json.dumps({
        "restore_settings": settings, "restore_data": data, "backup_created_at": "2026-01-02T03:04:05Z",
    }), encoding="utf-8")
    commands: list[list[str]] = []

    return root, commands


# TESTS
def test_apply_restore_data_restores_dump_and_records_success(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=False, data=True)

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is True
    assert result["message"] == "Backup vom 2026-01-02T03:04:05Z eingespielt: Daten"
    assert [command[3] for command in commands] == ["export", "import"]
    assert not (root / ".data/restore/staged").exists()
    assert not (root / ".data/restore/state.json").exists()
    assert (root / ".data/backup.pass").read_text(encoding="utf-8") == "safe-test-secret"


def test_apply_restore_settings_replaces_directories_and_leaves_missing_targets(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=True, data=False)
    (root / "config").mkdir()
    (root / "config/marathon.local.toml").write_text("old", encoding="utf-8")
    (root / ".data").mkdir(exist_ok=True)
    (root / ".data/smtp.pass").write_text("unchanged", encoding="utf-8")
    for directory in (root / ".cert/caddy", root / ".data/client"):
        directory.mkdir(parents=True)
        (directory / "old.txt").write_text("old", encoding="utf-8")

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is True
    assert [command[3] for command in commands] == ["export"]
    assert not (root / ".cert/caddy/old.txt").exists()
    assert (root / ".cert/caddy/Caddyfile").is_file()
    assert not (root / ".data/client/old.txt").exists()
    assert (root / ".data/client/client.json").is_file()
    assert (root / ".data/smtp.pass").read_text(encoding="utf-8") == "unchanged"
    assert not (root / "config/custom-root.crt").exists()
    assert not (root / "files/prod-root.crt").exists()
    assert (root / ".data/restore/apply_settings.json").is_file()


def test_apply_restore_settings_restores_microsoft365_file(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=True, data=False)
    staged = root / ".data/restore/staged"
    microsoft365 = staged / "files/microsoft365.json"
    microsoft365.parent.mkdir(parents=True, exist_ok=True)
    source_file = tmp_path / "source" / "microsoft365.json"
    monkeypatch.setattr(server_config, "microsoft365_file", source_file, raising=False)
    microsoft365_module.generate_certificate(1)
    expected_bytes = source_file.read_bytes()
    source_file.replace(microsoft365)
    manifest = json.loads((staged / "manifest.json").read_text(encoding="utf-8"))
    paths = [item["path"] for item in manifest["files"]] + ["files/microsoft365.json"]
    _write_manifest(staged, paths)

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is True
    assert (root / ".data/microsoft365.json").read_bytes() == expected_bytes
    if os.name == "posix":
        assert (root / ".data/microsoft365.json").stat().st_mode & 0o777 == 0o600


def test_apply_restore_settings_and_data(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=True, data=True)

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is True
    assert result["message"].endswith(": Einstellungen und Daten")
    assert [command[3] for command in commands] == ["export", "import"]
    assert (root / ".data/restore/apply_settings.json").is_file()
    assert (root / ".data/backup.pass").read_text(encoding="utf-8") == "safe-test-secret"
    assert not (root / ".data/restore/staged").exists()


def test_manifest_hash_failure_does_not_call_database(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=False, data=True)
    dump = root / ".data/restore/staged/db.dump"
    dump.write_bytes(b"changed")

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is False
    assert result["message"].startswith("Einspielen fehlgeschlagen: Backup-Ablage beschädigt: db.dump")
    assert commands == []
    assert not (root / ".data/restore/staged").exists()
    assert not (root / ".data/restore/state.json").exists()


def test_database_import_failure_rolls_back_database_and_settings(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=True, data=True)
    (root / "config").mkdir()
    (root / "config/marathon.local.toml").write_text("original", encoding="utf-8")

    def runner(command, **kwargs):
        commands.append(command)
        action = command[3]
        if action == "export":
            Path(command[-1]).write_bytes(b"before database")
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[-1].endswith("staged/db.dump"):
            return subprocess.CompletedProcess(command, 3, "", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    result = restore.apply_restore(root, runner=runner)

    assert result["ok"] is False
    assert result["message"].startswith("Einspielen fehlgeschlagen, vorheriger Stand wiederhergestellt: Datenbank-Import fehlgeschlagen (Exit-Code 3)")
    assert [command[3] for command in commands] == ["export", "import", "import"]
    assert commands[-1][-1].endswith("before/db.dump")
    assert (root / "config/marathon.local.toml").read_text(encoding="utf-8") == "original"
    assert not (root / ".data/restore/apply_settings.json").exists()
    assert not (root / ".data/restore/staged").exists()


def test_failed_rollback_keeps_before_backup(tmp_path, monkeypatch):
    root, _ = _setup_restore(tmp_path, settings=False, data=True)

    def runner(command, **kwargs):
        if command[3] == "export":
            Path(command[-1]).write_bytes(b"before")
            return subprocess.CompletedProcess(command, 0, "", "")
        return subprocess.CompletedProcess(command, 4, "", "")

    result = restore.apply_restore(root, runner=runner)

    assert result["ok"] is False
    assert result["message"].endswith("– Sicherung unter .data/restore/before")
    assert (root / ".data/restore/before/db.dump").is_file()
    assert not (root / ".data/restore/staged").exists()
    assert not (root / ".data/restore/state.json").exists()


def test_settings_failure_rolls_back_files_and_cleans_staging(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=True, data=False)
    target = root / "config" / "marathon.local.toml"
    target.parent.mkdir(parents=True)
    target.write_text("original", encoding="utf-8")

    def partial_apply(targets):
        _entry, source, target_path, _is_directory = targets[0]
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(source.read_bytes())
        raise OSError("settings write failed")

    monkeypatch.setattr(restore, "_apply_settings", partial_apply)
    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is False
    assert result["message"] == (
        "Einspielen fehlgeschlagen, vorheriger Stand wiederhergestellt: settings write failed"
    )
    assert target.read_text(encoding="utf-8") == "original"
    assert not (root / ".data/restore/staged").exists()
    assert not (root / ".data/restore/state.json").exists()


@pytest.mark.parametrize("prod_root_ca", ["../outside.crt", "config/custom-root.crt"])
def test_legacy_prod_root_ca_metadata_is_ignored(tmp_path, prod_root_ca):
    root, commands = _setup_restore(tmp_path, settings=True, data=False)
    manifest_path = root / ".data/restore/staged/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["prod_root_ca"] = prod_root_ca
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is True
    assert result["message"].endswith(": Einstellungen")
    assert [command[3] for command in commands] == ["export"]
    assert not (root.parent / "outside.crt").exists()
    assert not (root / "config/custom-root.crt").exists()
    assert not (root / ".data/restore/staged").exists()
    assert not (root / ".data/restore/state.json").exists()


def test_program_timeout_is_reported_and_staging_is_removed(tmp_path, monkeypatch):
    root, _ = _setup_restore(tmp_path, settings=True, data=False)

    def runner(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    result = restore.apply_restore(root, runner=runner)

    assert result["ok"] is False
    assert result["message"] == "Einspielen fehlgeschlagen: Zeitlimit überschritten: marathon.server.db export"
    assert not (root / ".data/restore/staged").exists()
    assert not (root / ".data/restore/state.json").exists()


def test_missing_state_or_staged_writes_failure_result(tmp_path):
    result = restore.apply_restore(tmp_path)
    result_file = tmp_path / ".data/restore/result.json"

    assert result["ok"] is False
    assert result["message"] == "Einspielen fehlgeschlagen: Einspiel-Ablage fehlt"
    assert json.loads(result_file.read_text(encoding="utf-8")) == result


def _run_success(command, kwargs, commands):
    commands.append(command)
    assert command[1:3] == ["-m", "marathon.server.db"]
    python_name = "Scripts/python.exe" if restore.os.name == "nt" else "bin/python"
    assert Path(command[0]) == kwargs["cwd"] / ".venv" / python_name
    assert command[3] in {"export", "import"}
    assert kwargs["timeout"] == 1800
    if command[3] == "export":
        dump_path = Path(command[-1])
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        dump_path.write_bytes(b"before database")
    return subprocess.CompletedProcess(command, 0, "", "")


def test_program_start_failure_uses_database_command_name(tmp_path, monkeypatch):
    root, _ = _setup_restore(tmp_path, settings=True, data=False)

    def runner(command, **kwargs):
        raise FileNotFoundError("missing interpreter")

    result = restore.apply_restore(root, runner=runner)

    assert result["ok"] is False
    assert result["message"] == (
        "Einspielen fehlgeschlagen: marathon.server.db export konnte nicht gestartet werden: missing interpreter"
    )
    assert not (root / ".data/restore/staged").exists()


def test_manifest_traversal_fails_before_database_call(tmp_path, monkeypatch):
    root, commands = _setup_restore(tmp_path, settings=False, data=True)
    manifest_path = root / ".data/restore/staged/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "../outside.dump"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = restore.apply_restore(root, runner=lambda command, **kwargs: _run_success(command, kwargs, commands))

    assert result["ok"] is False
    assert result["message"] == "Einspielen fehlgeschlagen: Backup-Ablage beschädigt: ../outside.dump"
    assert commands == []
