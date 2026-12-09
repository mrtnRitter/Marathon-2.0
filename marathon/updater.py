"""Install staged updates with backups and automatic rollback."""

# IMPORTS
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable


# CONFIG
protected_paths = (
    ".data", ".venv", ".tools", ".cert", ".build", ".git", ".monarch",
    "ui/node_modules", "config/marathon.local.toml",
)
_protected_path_names = frozenset(path.casefold() for path in protected_paths)
_version_pattern = re.compile(r'^\s*app_version\s*=\s*["\'](\d+\.\d+\.\d+)["\']\s*$', re.MULTILINE)
_sha256_pattern = re.compile(r"^[0-9a-fA-F]{64}$")
_client_file_names = ("MarathonWorker.exe", "client.json")


# FUNC
def _make_writable(path: str | Path) -> None:
    os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)


def _is_protected(relative: Path) -> bool:
    return relative.as_posix().casefold() in _protected_path_names


def _remove_readonly(function: Callable, path: str, error_info: tuple) -> None:
    error = error_info[1]
    if not isinstance(error, PermissionError):
        raise error
    _make_writable(path)
    function(path)


def _remove_path(path: Path) -> None:
    if path.is_symlink():
        path.unlink()
    elif path.exists() and not path.is_dir():
        try:
            path.unlink()
        except PermissionError:
            _make_writable(path)
            path.unlink()
    elif path.is_dir():
        shutil.rmtree(path, onerror=_remove_readonly)


def _copy_contents(source: Path, destination: Path, relative: Path = Path(), *, filter_protected: bool = True) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        relative_item = relative / item.name
        if filter_protected and _is_protected(relative_item):
            continue
        target = destination / item.name
        if item.is_symlink():
            _remove_path(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(os.readlink(item), target_is_directory=item.is_dir())
        elif item.is_dir():
            if target.exists() and not target.is_dir():
                _remove_path(target)
            target.mkdir(parents=True, exist_ok=True)
            _copy_contents(item, target, relative_item, filter_protected=filter_protected)
        else:
            if target.is_dir() and not target.is_symlink():
                _remove_path(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target, follow_symlinks=False)


def _remove_unprotected(root: Path, relative: Path = Path()) -> None:
    for item in root.iterdir():
        relative_item = relative / item.name
        if _is_protected(relative_item):
            continue
        if item.is_dir() and not item.is_symlink():
            _remove_unprotected(item, relative_item)
            if not any(item.iterdir()):
                item.rmdir()
        else:
            _remove_path(item)


def _read_state(path: Path) -> dict:
    if not path.is_file():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("state.json ist ungültig")
    return value


def _load_manifest(staged: Path) -> list[dict]:
    manifest_path = staged / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Update-Ablage beschädigt: manifest.json") from error
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        raise ValueError("Update-Ablage beschädigt: manifest.json")

    records = {}
    for record in manifest["files"]:
        if not isinstance(record, dict):
            raise ValueError("Update-Ablage beschädigt: manifest.json")
        relative = record.get("path")
        size = record.get("size")
        digest = record.get("sha256")
        if (
            not isinstance(relative, str)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
            or not isinstance(digest, str)
            or not _sha256_pattern.fullmatch(digest)
        ):
            raise ValueError("Update-Ablage beschädigt: manifest.json")
        package_path = PurePosixPath(relative)
        if (
            package_path.is_absolute()
            or package_path.as_posix() != relative
            or "\\" in relative
            or len(package_path.parts) < 2
            or package_path.parts[0] not in ("app", "wheels", "client", "client-tools")
            or any(part in ("", ".", "..") for part in package_path.parts)
            or (package_path.parts[0] == "client" and (
                len(package_path.parts) != 2 or package_path.parts[1] not in _client_file_names
            ))
            or (package_path.parts[0] == "client-tools" and (
                len(package_path.parts) < 3 or package_path.parts[1] != "marathon-runtime"
            ))
            or relative in records
        ):
            raise ValueError(f"Update-Ablage beschädigt: {relative}")
        records[relative] = (size, digest)

    client_paths = {path for path in records if path.startswith("client/")}
    if len(client_paths) == 1:
        included_path = next(iter(client_paths))
        missing_name = next(name for name in _client_file_names if f"client/{name}" != included_path)
        raise ValueError(f"Update-Ablage beschädigt: client/{missing_name}")
    runtime_paths = {path for path in records if path.startswith("client-tools/marathon-runtime/")}
    if runtime_paths and not client_paths:
        raise ValueError("Update-Ablage beschädigt: client-tools/marathon-runtime")
    if runtime_paths and "client-tools/marathon-runtime/runtime.json" not in runtime_paths:
        raise ValueError("Update-Ablage beschädigt: client-tools/marathon-runtime/runtime.json")

    for directory in (staged / "app", staged / "wheels"):
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError(f"Update-Ablage beschädigt: {directory.name}")
    client_dir = staged / "client"
    if (client_dir.exists() or client_dir.is_symlink()) and (
        not client_dir.is_dir() or client_dir.is_symlink()
    ):
        raise ValueError("Update-Ablage beschädigt: client")
    client_tools_dir = staged / "client-tools"
    if (client_tools_dir.exists() or client_tools_dir.is_symlink()) and (
        not client_tools_dir.is_dir() or client_tools_dir.is_symlink()
    ):
        raise ValueError("Update-Ablage beschädigt: client-tools")
    runtime_dir = client_tools_dir / "marathon-runtime"
    if (runtime_dir.exists() or runtime_dir.is_symlink()) and (
        not runtime_dir.is_dir() or runtime_dir.is_symlink()
    ):
        raise ValueError("Update-Ablage beschädigt: client-tools/marathon-runtime")
    actual = set()
    for directory_name in ("app", "wheels", "client", "client-tools"):
        directory = staged / directory_name
        if directory_name in ("client", "client-tools") and not directory.exists():
            continue
        for path in directory.rglob("*"):
            relative = path.relative_to(staged).as_posix()
            if path.is_symlink():
                raise ValueError(f"Update-Ablage beschädigt: {relative}")
            if path.is_file():
                actual.add(relative)
    for relative in sorted(set(records) | actual):
        record = records.get(relative)
        path = staged.joinpath(*PurePosixPath(relative).parts)
        if record is None or not path.is_file():
            raise ValueError(f"Update-Ablage beschädigt: {relative}")
        expected_size, expected_digest = record
        digest = hashlib.sha256()
        size = 0
        try:
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    size += len(chunk)
                    digest.update(chunk)
        except OSError as error:
            raise ValueError(f"Update-Ablage beschädigt: {relative}") from error
        if size != expected_size or digest.hexdigest().casefold() != expected_digest.casefold():
            raise ValueError(f"Update-Ablage beschädigt: {relative}")
    return manifest["files"]


def _run_name(command: list[str]) -> str:
    if "--update-finish" in command:
        return "build.py --update-finish"
    if "marathon.server.db" in command:
        operation_index = command.index("marathon.server.db") + 1
        if operation_index < len(command) and command[operation_index] in ("export", "import"):
            return f"marathon.server.db {command[operation_index]}"
    return Path(str(command[0])).name


def _run_command(
    runner: Callable[..., subprocess.CompletedProcess], command: list[str], *, timeout: int,
    cwd: Path | None = None, env: dict | None = None, update_dir: Path,
) -> subprocess.CompletedProcess:
    kwargs = {"timeout": timeout, "capture_output": True, "text": True}
    if cwd is not None:
        kwargs["cwd"] = cwd
    if env is not None:
        kwargs["env"] = env
    try:
        result = runner(command, **kwargs)
    except subprocess.TimeoutExpired as error:
        _emit(f"Zeitlimit überschritten: {_run_name(command)}", update_dir)
        raise ValueError(f"Zeitlimit überschritten: {_run_name(command)}") from error
    except OSError as error:
        message = f"{_run_name(command)} konnte nicht gestartet werden: {error}"
        _emit(message, update_dir)
        raise ValueError(message) from error
    for output in (getattr(result, "stdout", None), getattr(result, "stderr", None)):
        if output:
            _emit(output if output.endswith("\n") else output + "\n", update_dir)
    return result


def _emit(message: str, update_dir: Path) -> None:
    text = message if message.endswith("\n") else message + "\n"
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (OSError, BrokenPipeError):
        pass
    try:
        update_dir.mkdir(parents=True, exist_ok=True)
        with (update_dir / "update.log").open("a", encoding="utf-8", newline="\n") as log:
            log.write(text)
    except OSError:
        pass


def _backup(root: Path, backup: Path, runner: Callable[..., subprocess.CompletedProcess], update_dir: Path) -> None:
    if backup.exists() or backup.is_symlink():
        _remove_path(backup)
    program_backup = backup / "program"
    program_backup.mkdir(parents=True)
    _copy_contents(root, program_backup)
    shutil.copytree(root / ".venv", backup / "venv", symlinks=True)
    venv = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    command = [str(venv), "-m", "marathon.server.db", "export", str(backup / "db.dump")]
    result = _run_command(runner, command, timeout=900, cwd=root, update_dir=update_dir)
    if result.returncode:
        raise ValueError(f"Datenbank-Export fehlgeschlagen (Exit-Code {result.returncode})")


def _restore(
    root: Path, backup: Path, runner: Callable[..., subprocess.CompletedProcess], update_dir: Path,
    *, restore_runtime: bool,
) -> None:
    errors = []
    try:
        _remove_unprotected(root)
        _copy_contents(backup / "program", root)
    except Exception as error:
        errors.append(str(error))
    if restore_runtime:
        runtime_restored = False
        try:
            _remove_path(root / ".venv")
            shutil.copytree(backup / "venv", root / ".venv", symlinks=True)
            runtime_restored = True
        except Exception as error:
            errors.append(str(error))
        if runtime_restored:
            try:
                venv = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                command = [str(venv), "-m", "marathon.server.db", "import", str(backup / "db.dump")]
                result = _run_command(runner, command, timeout=900, cwd=root, update_dir=update_dir)
                if result.returncode:
                    raise ValueError(f"Datenbank-Import fehlgeschlagen (Exit-Code {result.returncode})")
            except Exception as error:
                errors.append(str(error))
    if errors:
        raise ValueError("; ".join(errors))


def _atomic_json(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _cleanup(update_dir: Path, *, remove_state: bool = True) -> None:
    errors = []
    paths = [update_dir / "staged"]
    if remove_state:
        paths.append(update_dir / "state.json")
    for path in paths:
        try:
            _remove_path(path)
        except OSError as error:
            errors.append(f"{path.name}: {error}")
    if errors:
        raise OSError("; ".join(errors))


def _exception_message(error: BaseException) -> str:
    if isinstance(error, ValueError):
        return str(error)
    if isinstance(error, KeyboardInterrupt):
        return "Update unterbrochen"
    if isinstance(error, SystemExit):
        return f"Update abgebrochen (Exit-Code {error.code})"
    return str(error) or error.__class__.__name__


def _run_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    except OSError:
        return None


def apply_update(
    root: Path = Path(__file__).resolve().parents[1],
    python: str = sys.executable,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict:
    """Install the staged update, restoring the previous app, environment, and database on failure."""
    root = Path(root).resolve()
    update_dir = root / ".data" / "update"
    state_path = update_dir / "state.json"
    staged = update_dir / "staged"
    backup = update_dir / "backup"
    try:
        update_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    state = {}
    try:
        state = _read_state(state_path)
    except Exception:
        pass
    version = state.get("version") if isinstance(state.get("version"), str) else "?"
    server_worker_status = state.get("server_worker_status")
    version = version or "?"
    old_version = "?"
    run_before = _run_hash(root / "run.py")
    step3_started = False
    step4_started = False
    succeeded = False
    restart_notice = False
    error_message = ""
    restoration_error = ""
    cleanup_error_message = ""

    try:
        if Path(sys.prefix).resolve() == (root / ".venv").resolve():
            raise ValueError("run.py mit System-Python starten")
        if not state_path.is_file() or not staged.is_dir():
            raise ValueError("Update-Ablage fehlt")
        state = _read_state(state_path)
        version = state.get("version") if isinstance(state.get("version"), str) else "?"
        version = version or "?"
        server_worker_status = state.get("server_worker_status")
        _load_manifest(staged)
        version_source = root / "marathon" / "common" / "version.py"
        match = _version_pattern.search(version_source.read_text(encoding="utf-8"))
        if match:
            old_version = match.group(1)
        _backup(root, backup, runner, update_dir)
        step3_started = True
        _remove_unprotected(root)
        _copy_contents(staged / "app", root)
        step4_started = True
        command = [python, "build.py", "--update-finish", "--wheels", str(staged / "wheels")]
        result = _run_command(runner, command, timeout=1500, cwd=root, update_dir=update_dir)
        if result.returncode:
            raise ValueError(f"build.py --update-finish fehlgeschlagen (Exit-Code {result.returncode})")
        _cleanup(update_dir, remove_state=False)
        succeeded = True
        restart_notice = _run_hash(root / "run.py") != run_before
    except BaseException as error:
        error_message = _exception_message(error)
        if step3_started:
            try:
                _restore(root, backup, runner, update_dir, restore_runtime=step4_started)
            except Exception as restore_error:
                restoration_error = str(restore_error)
        try:
            _cleanup(update_dir, remove_state=False)
        except OSError as cleanup_error:
            cleanup_error_message = f"; Bereinigung fehlgeschlagen: {cleanup_error}"

    error_message += cleanup_error_message
    if succeeded:
        message = f"Update auf {version} installiert"
    elif restoration_error:
        details = f"{error_message}; {restoration_error}" if error_message else restoration_error
        message = (
            f"Update auf {version} fehlgeschlagen, Wiederherstellung von Version {old_version} fehlgeschlagen: "
            f"{details} – Sicherung unter .data/update/backup"
        )
    elif step3_started:
        message = f"Update auf {version} fehlgeschlagen, Version {old_version} wiederhergestellt: {error_message}"
    else:
        message = f"Update auf {version} fehlgeschlagen: {error_message}"
    result_value = {
        "version": version,
        "ok": succeeded,
        "message": message,
        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "server_worker_status": server_worker_status,
    }
    try:
        _atomic_json(update_dir / "result.json", result_value)
    except Exception as error:
        save_error = f"Ergebnis konnte nicht gespeichert werden: {error}"
        _emit(save_error, update_dir)
        result_value["ok"] = False
        result_value["message"] = save_error
        return result_value
    _emit(message, update_dir)
    if succeeded and restart_notice:
        _emit("run.py wurde aktualisiert – bei Gelegenheit neu starten", update_dir)
    try:
        _remove_path(state_path)
    except OSError as error:
        _emit(f"Update-Status konnte nicht entfernt werden: {error}", update_dir)
        result_value["ok"] = False
    return result_value


# MAIN
def main() -> int:
    """Run the updater for this project and return a process exit status."""
    try:
        result = apply_update()
    except BaseException as error:
        print(f"Update fehlgeschlagen: {_exception_message(error)}")
        return 1
    return 0 if result.get("ok") else 1


# EXEC
if __name__ == "__main__":
    sys.exit(main())
