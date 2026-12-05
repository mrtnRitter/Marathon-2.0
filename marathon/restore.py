"""Apply a staged Marathon backup and preserve a rollback copy."""

# IMPORTS
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable

from marathon.updater import _atomic_json, _copy_contents, _remove_path


# CONFIG
app_name = "marathon-restore"
app_version = "2.0.0"
program_timeout_s = 1800
root_dir = Path(__file__).resolve().parents[1]


# FUNC
def _emit(message: str, restore_dir: Path) -> None:
    text = message if message.endswith("\n") else message + "\n"
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (BrokenPipeError, OSError):
        pass
    try:
        restore_dir.mkdir(parents=True, exist_ok=True)
        with (restore_dir / "restore.log").open("a", encoding="utf-8", newline="\n") as log:
            log.write(text)
    except OSError:
        pass


def _program_name(action: str) -> str:
    return f"marathon.server.db {action}"


def _run_program(
    runner: Callable[..., subprocess.CompletedProcess], command: list[str], action: str, root: Path,
    restore_dir: Path,
) -> subprocess.CompletedProcess:
    program = _program_name(action)
    try:
        result = runner(command, cwd=root, timeout=program_timeout_s, capture_output=True, text=True)
    except subprocess.TimeoutExpired as error:
        message = f"Zeitlimit überschritten: {program}"
        _emit(message, restore_dir)
        raise ValueError(message) from error
    except OSError as error:
        message = f"{program} konnte nicht gestartet werden: {error}"
        _emit(message, restore_dir)
        raise ValueError(message) from error
    for output in (getattr(result, "stdout", None), getattr(result, "stderr", None)):
        if output:
            _emit(output, restore_dir)
    if result.returncode:
        operation = "Export" if action == "export" else "Import"
        raise ValueError(f"Datenbank-{operation} fehlgeschlagen (Exit-Code {result.returncode})")
    return result


def _database_program(
    root: Path, action: str, dump_path: Path, runner: Callable[..., subprocess.CompletedProcess],
    restore_dir: Path,
) -> None:
    python_name = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    venv = root / ".venv" / python_name
    command = [str(venv), "-m", "marathon.server.db", action, str(dump_path)]
    _run_program(runner, command, action, root, restore_dir)


def _restore_database(
    root: Path, dump_path: Path, runner: Callable[..., subprocess.CompletedProcess], restore_dir: Path,
) -> None:
    _database_program(root, "import", dump_path, runner, restore_dir)


def _manifest_path(value: object) -> tuple[str, PurePosixPath]:
    path = value if isinstance(value, str) else str(value)
    relative = PurePosixPath(path)
    windows_path = PureWindowsPath(path)
    if (
        not isinstance(value, str)
        or not path
        or not relative.parts
        or relative.is_absolute()
        or windows_path.is_absolute()
        or bool(windows_path.drive)
        or "\\" in path
        or relative.as_posix() != path
        or any(part in ("", ".", "..") for part in relative.parts)
    ):
        raise ValueError(f"Backup-Ablage beschädigt: {path}")
    return path, relative


def _validate_manifest(staged: Path) -> tuple[dict, list[str]]:
    if staged.is_symlink():
        raise ValueError("Backup-Ablage beschädigt: manifest.json")
    try:
        manifest = json.loads((staged / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Backup-Ablage beschädigt: manifest.json") from error
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise ValueError("Backup-Ablage beschädigt: manifest.json")

    paths = []
    seen = set()
    for record in manifest["files"]:
        if not isinstance(record, dict):
            raise ValueError("Backup-Ablage beschädigt: manifest.json")
        relative, path = _manifest_path(record.get("path"))
        size = record.get("size")
        digest = record.get("sha256")
        if relative in seen or type(size) is not int or size < 0 or not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(f"Backup-Ablage beschädigt: {relative}")
        if any(character not in "0123456789abcdefABCDEF" for character in digest):
            raise ValueError(f"Backup-Ablage beschädigt: {relative}")
        file_path = staged.joinpath(*path.parts)
        cursor = file_path
        while cursor != staged:
            if cursor.is_symlink():
                raise ValueError(f"Backup-Ablage beschädigt: {relative}")
            cursor = cursor.parent
        try:
            actual_size = 0
            checksum = hashlib.sha256()
            with file_path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    actual_size += len(chunk)
                    checksum.update(chunk)
        except OSError as error:
            raise ValueError(f"Backup-Ablage beschädigt: {relative}") from error
        if actual_size != size or checksum.hexdigest().casefold() != digest.casefold():
            raise ValueError(f"Backup-Ablage beschädigt: {relative}")
        paths.append(relative)
        seen.add(relative)

    prod_root_ca = manifest.get("prod_root_ca")
    if prod_root_ca is not None:
        try:
            _manifest_path(prod_root_ca)
        except ValueError as error:
            raise ValueError("Backup-Ablage beschädigt: prod_root_ca") from error
    return manifest, paths


def _settings_targets(root: Path, staged: Path, manifest: dict, paths: list[str]) -> list[tuple[str, Path, Path, bool]]:
    records = set(paths)
    targets: list[tuple[str, Path, Path, bool]] = []
    file_map = {
        "files/local.toml": Path("config/marathon.local.toml"),
        "files/smtp.pass": Path(".data/smtp.pass"),
        "files/signing/package_ed25519.pem": Path(".data/signing/package_ed25519.pem"),
    }
    for backup_path, target_path in file_map.items():
        if backup_path in records:
            targets.append((backup_path, staged / backup_path, root / target_path, False))

    directories = (
        ("files/cert/caddy/", Path(".cert/caddy")),
        ("files/client/", Path(".data/client")),
    )
    for backup_prefix, target_path in directories:
        if any(path.startswith(backup_prefix) for path in records):
            backup_entry = backup_prefix.rstrip("/")
            targets.append((backup_entry, staged / backup_entry, root / target_path, True))

    if "files/prod-root.crt" in records:
        prod_root_ca = manifest.get("prod_root_ca")
        if prod_root_ca is None:
            raise ValueError("Backup-Ablage beschädigt: prod_root_ca")
        _target, relative = _manifest_path(prod_root_ca)
        targets.append(("files/prod-root.crt", staged / "files/prod-root.crt", root.joinpath(*relative.parts), False))
    return targets


def _snapshot_settings(targets: list[tuple[str, Path, Path, bool]], before_dir: Path) -> list[tuple[Path, Path, bool]]:
    snapshots = []
    for entry, _source, target, is_directory in targets:
        snapshot = before_dir / "files" / entry.removeprefix("files/")
        existed = target.exists() or target.is_symlink()
        if existed:
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            if is_directory and target.is_dir() and not target.is_symlink():
                _copy_contents(target, snapshot, filter_protected=False)
            else:
                shutil.copy2(target, snapshot, follow_symlinks=False)
        snapshots.append((target, snapshot, existed))
    return snapshots


def _apply_settings(targets: list[tuple[str, Path, Path, bool]]) -> None:
    for _entry, source, target, is_directory in targets:
        _remove_path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if is_directory:
            _copy_contents(source, target, filter_protected=False)
        else:
            shutil.copy2(source, target, follow_symlinks=False)


def _rollback_settings(snapshots: list[tuple[Path, Path, bool]]) -> None:
    for target, snapshot, existed in snapshots:
        _remove_path(target)
        if not existed:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if snapshot.is_dir() and not snapshot.is_symlink():
            _copy_contents(snapshot, target, filter_protected=False)
        else:
            shutil.copy2(snapshot, target, follow_symlinks=False)


def _finished_at() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def apply_restore(
    root: Path = root_dir, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict:
    """Apply the staged backup under ``root`` and return its durable result."""
    root = Path(root)
    restore_dir = root / ".data" / "restore"
    staged = restore_dir / "staged"
    state_path = restore_dir / "state.json"
    result_path = restore_dir / "result.json"
    state = {}
    database_started = False
    settings_started = False
    snapshots: list[tuple[Path, Path, bool]] = []
    message = ""
    ok = False

    try:
        if not state_path.is_file() or not staged.is_dir():
            raise ValueError("Einspiel-Ablage fehlt")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if (
            not isinstance(state, dict)
            or type(state.get("restore_settings")) is not bool
            or type(state.get("restore_data")) is not bool
            or not (state["restore_settings"] or state["restore_data"])
            or not isinstance(state.get("backup_created_at"), str)
        ):
            raise ValueError("state.json ist ungültig")
        manifest, paths = _validate_manifest(staged)
        targets = _settings_targets(root, staged, manifest, paths) if state["restore_settings"] else []

        before_dir = restore_dir / "before"
        _remove_path(before_dir)
        before_dir.mkdir(parents=True)
        _database_program(root, "export", before_dir / "db.dump", runner, restore_dir)
        snapshots = _snapshot_settings(targets, before_dir)

        if state["restore_data"]:
            database_started = True
            _restore_database(root, staged / "db.dump", runner, restore_dir)
        if state["restore_settings"]:
            settings_started = True
            _apply_settings(targets)

        apply_settings = staged / "apply_settings.json"
        if apply_settings.is_file():
            destination = restore_dir / "apply_settings.json"
            _remove_path(destination)
            shutil.move(str(apply_settings), destination)
        backup_pass = staged / "backup.pass"
        if backup_pass.is_file():
            destination = root / ".data" / "backup.pass"
            _remove_path(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(backup_pass), destination)

        if state["restore_settings"] and state["restore_data"]:
            parts = "Einstellungen und Daten"
        elif state["restore_settings"]:
            parts = "Einstellungen"
        else:
            parts = "Daten"
        message = f"Backup vom {state['backup_created_at']} eingespielt: {parts}"
        ok = True
    except Exception as error:
        detail = str(error) or error.__class__.__name__
        message = f"Einspielen fehlgeschlagen: {detail}"
        if database_started or settings_started:
            rollback_error = None
            if database_started:
                try:
                    _restore_database(root, restore_dir / "before" / "db.dump", runner, restore_dir)
                except Exception as restore_error:
                    rollback_error = str(restore_error) or restore_error.__class__.__name__
            if settings_started or (database_started and state.get("restore_settings")):
                try:
                    _rollback_settings(snapshots)
                except Exception as restore_error:
                    rollback_error = rollback_error or str(restore_error) or restore_error.__class__.__name__
            if rollback_error:
                message = (
                    f"Einspielen fehlgeschlagen, Wiederherstellung fehlgeschlagen: {rollback_error} "
                    "– Sicherung unter .data/restore/before"
                )
            else:
                message = f"Einspielen fehlgeschlagen, vorheriger Stand wiederhergestellt: {detail}"
        _remove_path(restore_dir / "apply_settings.json")

    try:
        _emit(message, restore_dir)
    finally:
        result = {"ok": ok, "message": message, "finished_at": _finished_at()}
        try:
            _atomic_json(result_path, result)
        finally:
            try:
                _remove_path(staged)
            finally:
                _remove_path(state_path)
    return result


def main() -> int:
    """Run restore for the current project and return a process exit code."""
    return 0 if apply_restore()["ok"] else 1


# EXEC
if __name__ == "__main__":
    raise SystemExit(main())
