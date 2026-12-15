# IMPORTS
import base64
import hashlib
import logging
import os
import shutil
import ssl
import sys
import tempfile
from pathlib import Path
from typing import Callable, Mapping, Protocol

from marathon.client.local_state import (
    Bootstrap,
    VersionState,
    delete_credentials,
    exe_name,
    load_version_state,
    save_server_data,
    save_version_state,
    version_exe,
)


# CONFIG
app_key = "MarathonWorker"
display_name = "Marathon-Worker"
thumbprint_file = "root_ca_thumbprint.txt"
main_log = logging.getLogger(__name__)
_running_message = "Marathon-Worker läuft bereits. Bitte im Tray-Menü „Beenden“ wählen und den Vorgang erneut starten."
_certificate_warning = "Stammzertifikat konnte nicht importiert werden. Browser vertrauen dem Server dann nicht."


# FUNC
class InstallerOps(Protocol):
    """Platform operations used by the installer and uninstall flow."""

    def confirm(self, title: str, text: str) -> bool: ...

    def message(self, title: str, text: str, error: bool = False) -> None: ...

    def set_run_entry(self, name: str, command: str | None) -> None: ...

    def set_uninstall_entry(self, key: str, values: Mapping[str, str | int] | None) -> None: ...

    def import_root_cert(self, pem_path: Path) -> bool: ...

    def remove_root_cert(self, thumbprint: str) -> bool: ...

    def launch(self, args: list[str]) -> None: ...

    def schedule_delete(self, path: Path) -> None: ...


def _normalized_path(path: str | Path) -> str | None:
    try:
        return os.path.normcase(os.path.realpath(os.fspath(path)))
    except (OSError, TypeError, ValueError):
        return None


def is_installation_process_running(base: Path) -> bool:
    """Return whether another Windows process is running from the installation directory."""
    if os.name != "nt":
        return False

    import psutil

    base_path = _normalized_path(base)
    current_exe = _normalized_path(sys.executable)
    if base_path is None:
        return True

    own_pid = os.getpid()
    parent_pid = os.getppid()
    for process in psutil.process_iter(["pid", "exe"]):
        try:
            process_info = process.info
            process_pid = process_info.get("pid")
            executable = process_info.get("exe")
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
        executable_path = _normalized_path(executable) if executable else None
        if executable_path is None or process_pid == own_pid:
            continue
        if process_pid == parent_pid and executable_path == current_exe:
            continue
        try:
            if os.path.commonpath((base_path, executable_path)) == base_path:
                return True
        except ValueError:
            continue
    return False


def stop_installation_processes(base: Path, timeout_s: float = 10) -> bool:
    """Stop processes from the installation folder within a bounded time."""
    if os.name != "nt":
        return True

    import psutil

    base_path = _normalized_path(base)
    current_exe = _normalized_path(sys.executable)
    if base_path is None:
        return False

    own_pid = os.getpid()
    parent_pid = os.getppid()
    processes = []
    for process in psutil.process_iter(["pid", "exe"]):
        try:
            process_info = process.info
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            return False
        process_pid = process_info.get("pid")
        executable = process_info.get("exe")
        executable_path = _normalized_path(executable) if executable else None
        if executable_path is None or process_pid == own_pid:
            continue
        if process_pid == parent_pid and executable_path == current_exe:
            continue
        try:
            if os.path.commonpath((base_path, executable_path)) == base_path:
                processes.append(process)
        except ValueError:
            continue

    if not processes:
        return True

    timeout = min(max(float(timeout_s), 0.0), 10.0)
    access_denied = False
    active = []
    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            access_denied = True
        active.append(process)

    if not active:
        return not access_denied

    try:
        _gone, alive = psutil.wait_procs(active, timeout=timeout)
    except psutil.NoSuchProcess:
        alive = []
    except psutil.AccessDenied:
        alive = active
        access_denied = True

    kill_pending = []
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            access_denied = True
        kill_pending.append(process)

    if not kill_pending:
        return not access_denied

    try:
        _gone, still_alive = psutil.wait_procs(kill_pending, timeout=5)
    except psutil.NoSuchProcess:
        still_alive = []
    except psutil.AccessDenied:
        still_alive = kill_pending
        access_denied = True
    return not still_alive and not access_denied


def _checked_pid(pid: int) -> str:
    if type(pid) is not int or pid <= 0:
        raise ValueError("Prozess-ID muss eine positive Ganzzahl sein")
    return str(pid)


def _close_installation_log(base: Path) -> None:
    log_path = _normalized_path(base / "logs" / "client.log")
    if log_path is None:
        return
    root_logger = logging.getLogger()
    for handler in tuple(root_logger.handlers):
        handler_path = getattr(handler, "baseFilename", None)
        if handler_path is not None and _normalized_path(handler_path) == log_path:
            root_logger.removeHandler(handler)
            handler.close()


def root_ca_thumbprint(root_ca_pem: str) -> str:
    """Return the lowercase SHA-1 fingerprint of a PEM-encoded root certificate."""
    return hashlib.sha1(ssl.PEM_cert_to_DER_cert(root_ca_pem)).hexdigest()


def is_installed_copy(exe_path: Path, base: Path) -> bool:
    """Return whether ``exe_path`` resolves to the installed starter or a versioned client."""
    resolved_exe = exe_path.resolve()
    resolved_base = base.resolve()
    if resolved_exe == (resolved_base / exe_name).resolve():
        return True
    try:
        relative_path = resolved_exe.relative_to((resolved_base / "versions").resolve())
    except ValueError:
        return False
    if len(relative_path.parts) != 2 or relative_path.name != exe_name:
        return False
    try:
        return version_exe(resolved_base, relative_path.parts[0]).resolve() == resolved_exe
    except ValueError:
        return False


def install(
    exe_path: Path,
    bootstrap: Bootstrap,
    base: Path,
    ops: InstallerOps,
    is_running: Callable[[], bool],
) -> int:
    """Install the client for the current user and start its installed copy."""
    if is_running() or is_installation_process_running(base):
        ops.message(display_name, _running_message)
        return 1
    if not ops.confirm(
        "Marathon-Worker installieren",
        "Marathon-Worker auf diesem Rechner installieren? Der Worker startet danach automatisch mit Windows.",
    ):
        return 1

    starter = base / exe_name
    try:
        versioned_exe = version_exe(base, bootstrap.client_version)
        base.mkdir(parents=True, exist_ok=True)
        save_server_data(base, bootstrap)
        versioned_exe.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(exe_path, starter)
        shutil.copy2(exe_path, versioned_exe)

        old_state = load_version_state(base)
        previous = old_state.current if old_state and old_state.current != bootstrap.client_version else (
            old_state.previous if old_state else None
        )
        failed = old_state.failed if old_state else []
        save_version_state(base, VersionState(bootstrap.client_version, previous, False, failed))

        if bootstrap.root_ca_pem and ops.confirm(
            "Marathon-Worker installieren",
            "Stammzertifikat von Marathon installieren?",
        ):
            certificate_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", suffix=".crt", dir=base, delete=False
                ) as certificate_file:
                    certificate_path = Path(certificate_file.name)
                    certificate_file.write(bootstrap.root_ca_pem)
                imported = ops.import_root_cert(certificate_path)
            except OSError as error:
                imported = False
                main_log.warning("Stammzertifikat konnte nicht verarbeitet werden: %s", error)
            finally:
                if certificate_path is not None:
                    try:
                        certificate_path.unlink(missing_ok=True)
                    except OSError as error:
                        main_log.warning("Temporäres Stammzertifikat konnte nicht entfernt werden: %s", error)
            if not imported:
                ops.message(display_name, _certificate_warning)
            else:
                try:
                    (base / thumbprint_file).write_text(
                        root_ca_thumbprint(bootstrap.root_ca_pem), encoding="ascii"
                    )
                except (OSError, ValueError) as error:
                    main_log.warning("Stammzertifikat-Fingerabdruck konnte nicht gespeichert werden: %s", error)

        ops.set_run_entry(app_key, f'"{starter}"')
        ops.set_uninstall_entry(app_key, {
            "DisplayName": display_name,
            "DisplayVersion": bootstrap.client_version,
            "Publisher": "Marathon",
            "InstallLocation": str(base),
            "DisplayIcon": str(starter),
            "UninstallString": f'"{starter}" --uninstall',
            "NoModify": 1,
            "NoRepair": 1,
        })
        ops.launch([str(starter)])
    except OSError as error:
        ops.message(display_name, f"Installation fehlgeschlagen: {error}", error=True)
        return 1
    return 0


def uninstall(
    base: Path,
    ops: InstallerOps,
    is_running: Callable[[], bool],
    root_ca_pem: str = "",
) -> int:
    """Stop installation processes, remove user registration, and schedule files for deletion."""
    if not stop_installation_processes(base):
        ops.message(display_name, "Marathon-Worker ließ sich nicht beenden. Bitte den Vorgang erneut starten.")
        return 1

    thumbprint = None
    try:
        candidate = (base / thumbprint_file).read_text(encoding="ascii").strip().lower()
    except (OSError, UnicodeError):
        candidate = ""
    if len(candidate) == 40 and all(character in "0123456789abcdef" for character in candidate):
        thumbprint = candidate
    elif root_ca_pem:
        try:
            thumbprint = root_ca_thumbprint(root_ca_pem)
        except ValueError:
            pass

    if thumbprint is not None and not ops.remove_root_cert(thumbprint):
        ops.message(display_name, "Stammzertifikat konnte nicht entfernt werden.")

    ops.set_run_entry(app_key, None)
    ops.set_uninstall_entry(app_key, None)
    delete_credentials(base)
    _close_installation_log(base)
    ops.message(display_name, "Marathon-Worker wurde entfernt.")
    ops.schedule_delete(base)
    return 0


def windows_ops() -> InstallerOps:
    """Build the Windows registry, dialog, certificate, process, and cleanup operations."""
    import subprocess
    import winreg
    import ctypes

    run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    uninstall_key_prefix = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

    class WindowsInstallerOps:
        def confirm(self, title: str, text: str) -> bool:
            result = ctypes.windll.user32.MessageBoxW(None, text, title, 0x00000004 | 0x00000020)
            return result == 6

        def message(self, title: str, text: str, error: bool = False) -> None:
            icon = 0x00000010 if error else 0x00000040
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x00000000 | icon)

        def set_run_entry(self, name: str, command: str | None) -> None:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE) as key:
                if command is None:
                    try:
                        winreg.DeleteValue(key, name)
                    except FileNotFoundError:
                        pass
                else:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

        def set_uninstall_entry(self, key: str, values: Mapping[str, str | int] | None) -> None:
            if values is None:
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{uninstall_key_prefix}\{key}")
                except FileNotFoundError:
                    pass
                return
            key_path = rf"{uninstall_key_prefix}\{key}"
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as registry_key:
                for name, value in values.items():
                    value_type = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
                    winreg.SetValueEx(registry_key, name, 0, value_type, value)

        def import_root_cert(self, pem_path: Path) -> bool:
            try:
                result = subprocess.run(
                    ["certutil", "-user", "-addstore", "Root", str(pem_path)],
                    timeout=120,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.TimeoutExpired):
                return False
            return result.returncode == 0

        def remove_root_cert(self, thumbprint: str) -> bool:
            try:
                result = subprocess.run(
                    ["certutil", "-user", "-delstore", "Root", thumbprint],
                    timeout=120,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.TimeoutExpired):
                return False
            return result.returncode == 0

        def launch(self, args: list[str]) -> None:
            subprocess.Popen(
                args,
                close_fds=True,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )

        def schedule_delete(self, path: Path) -> None:
            if not path.is_absolute() or path.name != app_key:
                raise ValueError("Löschpfad muss absolut sein und auf einen MarathonWorker-Ordner zeigen")
            process_id = _checked_pid(os.getpid())
            parent_process_id = _checked_pid(os.getppid())
            script = "\n".join((
                "$process_ids = @([int]$env:MARATHON_DELETE_PID, [int]$env:MARATHON_DELETE_PARENT_PID)",
                "for ($attempt = 0; $attempt -lt 60; $attempt++) {",
                "    $process_running = $false",
                "    foreach ($process_id in $process_ids) {",
                "        if (Get-Process -Id $process_id -ErrorAction SilentlyContinue) {",
                "            $process_running = $true",
                "            break",
                "        }",
                "    }",
                "    if (-not $process_running) { break }",
                "    Start-Sleep -Seconds 1",
                "}",
                "for ($attempt = 0; $attempt -lt 60; $attempt++) {",
                "    if (-not (Test-Path -LiteralPath $env:MARATHON_DELETE_PATH)) { exit 0 }",
                "    Remove-Item -LiteralPath $env:MARATHON_DELETE_PATH -Recurse -Force -ErrorAction SilentlyContinue",
                "    if (-not (Test-Path -LiteralPath $env:MARATHON_DELETE_PATH)) { exit 0 }",
                "    Start-Sleep -Seconds 1",
                "}",
                "exit 1",
                "",
            ))
            encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
            environment = os.environ.copy()
            environment["MARATHON_DELETE_PATH"] = str(path)
            environment["MARATHON_DELETE_PID"] = process_id
            environment["MARATHON_DELETE_PARENT_PID"] = parent_process_id
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-EncodedCommand",
                    encoded_script,
                ],
                env=environment,
                close_fds=True,
                creationflags=(
                    subprocess.DETACHED_PROCESS
                    | subprocess.CREATE_NEW_PROCESS_GROUP
                    | subprocess.CREATE_NO_WINDOW
                ),
            )

    return WindowsInstallerOps()
