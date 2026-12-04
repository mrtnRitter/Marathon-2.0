"""Windows production installation support."""

# IMPORTS
import argparse
import importlib
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path, PureWindowsPath
from typing import Callable, Protocol

from marathon.server.config import caddy_root_cert, load_server_config, pg_bin_dir, pg_data_dir, root_dir


Runner = Callable[[list[str], float, Path | None], int]


# CONFIG
run_value_name = "MarathonServer"
run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"


# FUNC
class RegistryOps(Protocol):
    """Operations needed to manage the current user's startup entry."""

    def set_run_value(self, name: str, command: str) -> None:
        """Set one current-user startup command."""

    def delete_run_value(self, name: str) -> None:
        """Delete one current-user startup command."""


def tray_command(target: Path) -> str:
    """Return the quoted Windows command used to start the server tray."""
    windows_target = PureWindowsPath(target)
    pythonw = windows_target / ".tools" / "python" / "pythonw.exe"
    run_file = windows_target / "run.py"
    return f'"{pythonw}" "{run_file}" --tray'


def _target_path(path: Path, target: Path) -> Path:
    """Map a path under the source tree onto the installation directory."""
    return target / path.relative_to(root_dir)


def _default_runner(command: list[str], timeout: float, cwd: Path | None) -> int:
    """Run one bounded command without waiting for interactive input."""
    return subprocess.run(
        command,
        cwd=cwd,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        check=False,
    ).returncode


def _default_start_tray(command: list[str], cwd: Path) -> None:
    """Start the tray detached from the installer console."""
    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )


def _default_http_get(url: str, timeout: float) -> int:
    """Fetch one health response with a bounded request."""
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status


class _WindowsRegistry:
    """Use the current user's Windows Run registry key."""

    def set_run_value(self, name: str, command: str) -> None:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete_run_value(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE) as key:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass


def _command_text(command: list[str]) -> str:
    """Format a command for an actionable installation error."""
    return shlex.join(command)


def _run_checked(command: list[str], timeout: float, cwd: Path, runner: Runner) -> None:
    """Run one command with a timeout and require a successful exit."""
    try:
        result = runner(command, timeout, cwd)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{_command_text(command)} (Zeitlimit {timeout:g} s)") from error
    except Exception as error:
        raise RuntimeError(f"{_command_text(command)} ({error})") from error
    if result != 0:
        raise RuntimeError(f"{_command_text(command)} (Exit-Code {result})")


def _rollback(
    target: Path,
    remove_target_on_failure: bool,
    run_value_set: bool,
    registry: RegistryOps,
    runner: Runner,
) -> list[str]:
    """Attempt each applicable rollback step and return every failure."""
    errors = []

    if run_value_set:
        try:
            registry.delete_run_value(run_value_name)
        except BaseException as error:
            errors.append(str(error) or type(error).__name__)

    data_dir = _target_path(pg_data_dir, target)
    postmaster_pid = data_dir / "postmaster.pid"
    if postmaster_pid.exists():
        pg_ctl = _target_path(pg_bin_dir, target) / "pg_ctl.exe"
        try:
            _run_checked(
                [str(pg_ctl), "stop", "-D", str(data_dir), "-m", "fast", "-w", "-t", "30"],
                60,
                target,
                runner,
            )
        except BaseException as error:
            errors.append(str(error) or type(error).__name__)

    if remove_target_on_failure and target.exists():
        try:
            shutil.rmtree(target)
        except BaseException as error:
            errors.append(str(error) or type(error).__name__)
    return errors


def _health_url(config_file: Path) -> tuple[str, str]:
    """Read the server health URL and configured public address."""
    config = load_server_config(config_file)
    host = config.host
    if host in ("", "0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"http://{host}:{config.port}/api/v1/health", config.proxy.public_url


def install(
    target: Path,
    public_url: str,
    *,
    remove_target_on_failure: bool,
    runner: Runner | None = None,
    start_tray: Callable[[list[str], Path], None] | None = None,
    registry: RegistryOps | None = None,
    http_get: Callable[[str, float], int] | None = None,
    health_timeout_s: float = 120.0,
    health_poll_s: float = 2.0,
) -> int:
    """Install Windows production files, then start the tray and check health."""
    command_runner = runner if runner is not None else _default_runner
    tray_starter = start_tray if start_tray is not None else _default_start_tray
    registry_ops = registry if registry is not None else _WindowsRegistry()
    get = http_get if http_get is not None else _default_http_get
    python = str(target / ".tools" / "python" / "python.exe")
    pythonw = str(target / ".tools" / "python" / "pythonw.exe")
    run_file = str(target / "run.py")
    run_value_set = False

    try:
        _run_checked([python, str(target / "build.py"), "--install"], 1800, target, command_runner)
        _run_checked([python, "-m", "marathon.prod.windows", "--first-start"], 300, target, command_runner)
        _run_checked([python, str(target / "build.py"), "--client"], 1800, target, command_runner)
        registry_ops.set_run_value(run_value_name, tray_command(target))
        run_value_set = True
        tray_starter([pythonw, run_file, "--tray"], target)
    except BaseException as error:
        failure = "abgebrochen" if isinstance(error, KeyboardInterrupt) else (str(error) or type(error).__name__)
        print(f"Installation fehlgeschlagen: {failure}")
        for rollback_error in _rollback(
            target, remove_target_on_failure, run_value_set, registry_ops, command_runner
        ):
            print(f"Rückbau unvollständig: {rollback_error}")
        return 1

    try:
        health_url, _ = _health_url(target / "config" / "marathon.toml")
    except Exception:
        print(f"Tray gestartet, Server noch nicht erreichbar – Log: {target / '.data' / 'run.log'}")
        return 0

    get_time = time.monotonic
    deadline = get_time() + health_timeout_s
    while True:
        remaining = deadline - get_time()
        if remaining < 0:
            break
        try:
            status = get(health_url, min(3.0, max(0.0, remaining)))
            if status == 200 and get_time() <= deadline:
                print(f"Marathon läuft: {public_url}")
                print(f"Admin-Code: {target / 'marathon.cmd'} admin-code")
                return 0
        except Exception:
            pass

        remaining = deadline - get_time()
        if remaining <= 0:
            break
        time.sleep(min(max(0.0, health_poll_s), remaining))

    print(f"Tray gestartet, Server noch nicht erreichbar – Log: {target / '.data' / 'run.log'}")
    return 0


def first_start(
    root: Path,
    *,
    serve: Callable[..., int] | None = None,
    cert_timeout_s: float = 120.0,
    stop_timeout_s: float = 120.0,
    poll_s: float = 0.5,
) -> int:
    """Run the server until its local root certificate is created, then stop it."""
    root_string = str(root)
    if root_string not in sys.path:
        sys.path.insert(0, root_string)
    try:
        run_module = importlib.import_module("run")
        serve_fn = serve if serve is not None else run_module.serve
    except Exception as error:
        print(f"Erststart fehlgeschlagen: {error}")
        return 1

    stop_event = threading.Event()
    def run_server() -> None:
        try:
            serve_fn(stop_event=stop_event)
        except BaseException:
            pass

    thread = threading.Thread(target=run_server, daemon=True)
    try:
        thread.start()
    except Exception as error:
        print(f"Erststart fehlgeschlagen: {error}")
        return 1

    root_cert = _target_path(caddy_root_cert, root)
    deadline = time.monotonic() + cert_timeout_s
    while True:
        now = time.monotonic()
        if root_cert.exists() and now <= deadline:
            break
        if not thread.is_alive():
            print("Erststart beendet, bevor das Stammzertifikat erstellt war")
            return 1
        remaining = deadline - now
        if remaining <= 0:
            stop_event.set()
            thread.join(max(0.0, stop_timeout_s))
            print(f"Stammzertifikat nach {cert_timeout_s:g} s nicht erstellt")
            if thread.is_alive():
                print(f"Erststart endet nicht innerhalb von {stop_timeout_s:g} s")
            return 1
        time.sleep(min(max(0.0, poll_s), remaining))

    stop_event.set()
    thread.join(max(0.0, stop_timeout_s))
    if thread.is_alive():
        print(f"Erststart endet nicht innerhalb von {stop_timeout_s:g} s")
        return 1
    return 0


# MAIN
def main(argv: list[str] | None = None) -> int:
    """Run requested Windows production setup support command."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--first-start", action="store_true")
    args = parser.parse_args(argv)
    if args.first_start:
        return first_start(Path.cwd())
    parser.error("Es muss --first-start angegeben werden")
    return 2


# EXEC
if __name__ == "__main__":
    sys.exit(main())
