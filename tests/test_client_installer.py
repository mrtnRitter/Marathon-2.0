from __future__ import annotations

import base64
import hashlib
import importlib
import ssl
import sys
import types
from pathlib import Path
from typing import Mapping

import pytest

from marathon.common.version import app_version
from marathon.client.local_state import (
    Bootstrap,
    VersionState,
    load_server_data,
    load_version_state,
    save_server_data,
    save_version_state,
    save_credentials,
    WorkerCredentials,
    exe_name,
    version_exe,
)


class FakeInstallerOps:
    def __init__(
        self,
        *,
        import_result: bool = True,
        remove_result: bool = True,
        confirm_results: list[bool] | None = None,
    ) -> None:
        self.import_result = import_result
        self.remove_result = remove_result
        self.confirm_results = list(confirm_results) if confirm_results is not None else []
        self.confirmations: list[tuple[str, str]] = []
        self.messages: list[tuple[str, str, bool]] = []
        self.run_entries: list[tuple[str, str | None]] = []
        self.uninstall_entries: list[tuple[str, Mapping[str, str | int] | None]] = []
        self.imported_paths: list[Path] = []
        self.removed_thumbprints: list[str] = []
        self.launches: list[list[str]] = []
        self.scheduled_deletions: list[Path] = []

    def confirm(self, title: str, text: str) -> bool:
        self.confirmations.append((title, text))
        return self.confirm_results.pop(0) if self.confirm_results else True

    def message(self, title: str, text: str, error: bool = False) -> None:
        self.messages.append((title, text, error))

    def set_run_entry(self, name: str, command: str | None) -> None:
        self.run_entries.append((name, command))

    def set_uninstall_entry(self, key: str, values: Mapping[str, str | int] | None) -> None:
        self.uninstall_entries.append((key, values))

    def import_root_cert(self, pem_path: Path) -> bool:
        assert pem_path.exists()
        self.imported_paths.append(pem_path)
        return self.import_result

    def remove_root_cert(self, thumbprint: str) -> bool:
        self.removed_thumbprints.append(thumbprint)
        return self.remove_result

    def launch(self, args: list[str]) -> None:
        self.launches.append(args)

    def schedule_delete(self, path: Path) -> None:
        self.scheduled_deletions.append(path)


def test_root_ca_thumbprint_uses_der_sha1_and_rejects_invalid_pem() -> None:
    from marathon.client.installer import root_ca_thumbprint

    pem = ssl.DER_cert_to_PEM_cert(b"marathon-test")
    assert root_ca_thumbprint(pem) == hashlib.sha1(b"marathon-test").hexdigest()
    with pytest.raises(ValueError):
        root_ca_thumbprint("not a PEM certificate")


def test_install_creates_files_state_entries_imports_certificate_and_launches(tmp_path: Path) -> None:
    from marathon.client.installer import app_key, display_name, install

    source = tmp_path / "source.exe"
    source.write_bytes(b"client-exe")
    base = tmp_path / "profile" / "MarathonWorker"
    pem = ssl.DER_cert_to_PEM_cert(b"marathon-test")
    bootstrap = Bootstrap("https://server.example", pem, "1.2.3")
    ops = FakeInstallerOps(confirm_results=[True, True])

    assert install(source, bootstrap, base, ops, lambda: False) == 0

    starter = base / exe_name
    versioned = version_exe(base, "1.2.3")
    assert starter.read_bytes() == versioned.read_bytes() == b"client-exe"
    assert load_version_state(base) == VersionState("1.2.3")
    assert load_server_data(base) == Bootstrap("https://server.example", pem, app_version)
    thumbprint = hashlib.sha1(b"marathon-test").hexdigest()
    assert ops.confirmations == [
        (
            "Marathon-Worker installieren",
            "Marathon-Worker auf diesem Rechner installieren? Der Worker startet danach automatisch mit Windows.",
        ),
        (
            "Marathon-Worker installieren",
            "Stammzertifikat von Marathon installieren?",
        ),
    ]
    assert (base / "root_ca_thumbprint.txt").read_text(encoding="utf-8") == thumbprint
    assert ops.run_entries == [(app_key, f'"{starter}"')]
    assert ops.uninstall_entries == [(app_key, {
        "DisplayName": display_name,
        "DisplayVersion": "1.2.3",
        "Publisher": "Marathon",
        "InstallLocation": str(base),
        "DisplayIcon": str(starter),
        "UninstallString": f'"{starter}" --uninstall',
        "NoModify": 1,
        "NoRepair": 1,
    })]
    assert len(ops.imported_paths) == 1
    assert not ops.imported_paths[0].exists()
    assert ops.launches == [[str(starter)]]


def test_install_overwrites_existing_starter_and_version_files(tmp_path: Path) -> None:
    from marathon.client.installer import install

    source = tmp_path / "source.exe"
    source.write_bytes(b"new-client")
    base = tmp_path / "base"
    starter = base / exe_name
    versioned = version_exe(base, "1.0.0")
    starter.parent.mkdir(parents=True)
    versioned.parent.mkdir(parents=True)
    starter.write_bytes(b"old-starter")
    versioned.write_bytes(b"old-version")
    ops = FakeInstallerOps()

    assert install(source, Bootstrap("https://server.example", "", "1.0.0"), base, ops, lambda: False) == 0
    assert starter.read_bytes() == versioned.read_bytes() == b"new-client"
    assert ops.launches == [[str(starter)]]


def test_install_without_certificate_skips_import(tmp_path: Path) -> None:
    from marathon.client.installer import install

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    ops = FakeInstallerOps()

    assert install(source, Bootstrap("https://server.example", "", "1.0.0"), tmp_path / "base", ops, lambda: False) == 0
    assert ops.imported_paths == []
    assert ops.confirmations == [(
        "Marathon-Worker installieren",
        "Marathon-Worker auf diesem Rechner installieren? Der Worker startet danach automatisch mit Windows.",
    )]
    assert not (tmp_path / "base" / "root_ca_thumbprint.txt").exists()


def test_install_certificate_opt_out_continues_without_import_or_thumbprint(tmp_path: Path) -> None:
    from marathon.client.installer import install

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    ops = FakeInstallerOps(confirm_results=[True, False])

    assert install(source, Bootstrap("https://server.example", ssl.DER_cert_to_PEM_cert(b"marathon-test"), "1.0.0"), base, ops, lambda: False) == 0
    assert ops.confirmations[-1] == ("Marathon-Worker installieren", "Stammzertifikat von Marathon installieren?")
    assert ops.imported_paths == []
    assert not (base / "root_ca_thumbprint.txt").exists()
    assert ops.launches


def test_install_certificate_import_failure_warns_but_continues(tmp_path: Path) -> None:
    from marathon.client.installer import install

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    ops = FakeInstallerOps(import_result=False, confirm_results=[True, True])

    assert install(source, Bootstrap("https://server.example", ssl.DER_cert_to_PEM_cert(b"marathon-test"), "1.0.0"), base, ops, lambda: False) == 0
    assert any("Stammzertifikat konnte nicht importiert werden. Browser vertrauen dem Server dann nicht." == text for _, text, _ in ops.messages)
    assert not (base / "root_ca_thumbprint.txt").exists()
    assert ops.launches


def test_install_declined_makes_no_changes(tmp_path: Path) -> None:
    from marathon.client.installer import install

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    ops = FakeInstallerOps()
    ops.confirm_results = [False]

    assert install(source, Bootstrap("https://server.example", "pem", "1.0.0"), base, ops, lambda: False) == 1
    assert not base.exists()
    assert ops.run_entries == ops.uninstall_entries == ops.imported_paths == ops.launches == []


def test_install_when_client_running_stops_before_confirmation(tmp_path: Path) -> None:
    from marathon.client.installer import install

    ops = FakeInstallerOps()
    assert install(tmp_path / "missing.exe", Bootstrap("https://server.example", "", "1.0.0"), tmp_path / "base", ops, lambda: True) == 1
    assert ops.messages == [(
        "Marathon-Worker",
        "Marathon-Worker läuft bereits. Bitte im Tray-Menü „Beenden“ wählen und den Vorgang erneut starten.",
        False,
    )]
    assert ops.confirmations == []


def test_reinstall_records_old_current_as_previous_and_preserves_failed(tmp_path: Path) -> None:
    from marathon.client.installer import install

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    save_version_state(base, VersionState("1.0.0", "0.9.0", True, ["0.8.0"]))
    ops = FakeInstallerOps()

    assert install(source, Bootstrap("https://server.example", "", "2.0.0"), base, ops, lambda: False) == 0
    assert load_version_state(base) == VersionState("2.0.0", "1.0.0", False, ["0.8.0"])


def test_install_saves_and_replaces_server_data_before_copying_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from marathon.client import installer

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    save_server_data(base, Bootstrap("https://old.example", "old ca", "1.0.0"))
    bootstrap = Bootstrap("https://new.example", "new ca", "2.0.0")
    original_copy = installer.shutil.copy2
    copies = []

    def check_server_data_first(src: str | Path, dst: str | Path) -> str:
        assert load_server_data(base) == Bootstrap("https://new.example", "new ca", app_version)
        copies.append(dst)
        return original_copy(src, dst)

    monkeypatch.setattr(installer.shutil, "copy2", check_server_data_first)
    assert installer.install(source, bootstrap, base, FakeInstallerOps(), lambda: False) == 0
    assert len(copies) == 2


def test_install_copy_error_reports_failure_and_returns_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from marathon.client import installer

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    base.mkdir()
    (base / exe_name).write_bytes(b"old-starter")
    versioned_exe = version_exe(base, "1.0.0")
    versioned_exe.parent.mkdir(parents=True)
    versioned_exe.write_bytes(b"old-version")
    ops = FakeInstallerOps()
    original_copy = installer.shutil.copy2
    calls = 0

    def fail_second_copy(src: str | Path, dst: str | Path) -> str:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")
        return original_copy(src, dst)

    monkeypatch.setattr(installer.shutil, "copy2", fail_second_copy)
    assert installer.install(source, Bootstrap("https://server.example", "", "1.0.0"), base, ops, lambda: False) == 1
    assert ops.messages[-1][1] == "Installation fehlgeschlagen: disk full"
    assert ops.messages[-1][2] is True
    assert (base / exe_name).read_bytes() == b"exe"
    assert versioned_exe.read_bytes() == b"old-version"
    assert ops.launches == []


def test_is_installed_copy_accepts_starter_or_version_only(tmp_path: Path) -> None:
    from marathon.client.installer import is_installed_copy

    base = tmp_path / "base"
    starter = base / exe_name
    versioned = version_exe(base, "1.2.3")
    external = tmp_path / "other.exe"
    assert is_installed_copy(starter, base)
    assert is_installed_copy(versioned, base)
    assert not is_installed_copy(external, base)
    assert not is_installed_copy(base / "versions" / "not-version" / exe_name, base)


@pytest.mark.parametrize("failure_point", ["temporary_file_creation", "temporary_file_cleanup"])
def test_install_certificate_file_errors_do_not_abort_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure_point: str
) -> None:
    from marathon.client import installer

    source = tmp_path / "source.exe"
    source.write_bytes(b"exe")
    base = tmp_path / "base"
    ops = FakeInstallerOps(confirm_results=[True, True])

    if failure_point == "temporary_file_creation":
        def fail_temporary_file(*args: object, **kwargs: object) -> None:
            raise OSError("certificate file unavailable")

        monkeypatch.setattr(installer.tempfile, "NamedTemporaryFile", fail_temporary_file)
    else:
        original_unlink = Path.unlink

        def fail_certificate_cleanup(path: Path, *args: object, **kwargs: object) -> None:
            if path.suffix == ".crt":
                raise OSError("certificate file cannot be removed")
            original_unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", fail_certificate_cleanup)

    bootstrap = Bootstrap(
        "https://server.example", ssl.DER_cert_to_PEM_cert(b"marathon-test"), "1.0.0"
    )
    assert installer.install(source, bootstrap, base, ops, lambda: False) == 0
    assert ops.run_entries
    assert ops.launches == [[str(base / exe_name)]]


def test_install_process_check_excludes_self_and_matching_pyinstaller_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marathon.client import installer

    class AccessDenied(Exception):
        pass

    class NoSuchProcess(Exception):
        pass

    base = tmp_path / "MarathonWorker"
    current_exe = str(base / exe_name)
    fake_psutil = types.ModuleType("psutil")
    fake_psutil.AccessDenied = AccessDenied
    fake_psutil.NoSuchProcess = NoSuchProcess
    class RaisingProcess:
        def __init__(self, error: Exception) -> None:
            self.error = error

        @property
        def info(self) -> dict[str, object]:
            raise self.error

    fake_psutil.process_iter = lambda attrs: iter([
        types.SimpleNamespace(info={"pid": 100, "exe": current_exe}),
        types.SimpleNamespace(info={"pid": 101, "exe": current_exe}),
        RaisingProcess(AccessDenied()),
        RaisingProcess(NoSuchProcess()),
    ])
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    monkeypatch.setattr(installer.os, "name", "nt")
    monkeypatch.setattr(installer.os, "getpid", lambda: 100)
    monkeypatch.setattr(installer.os, "getppid", lambda: 101)
    monkeypatch.setattr(installer.sys, "executable", current_exe)

    assert installer.is_installation_process_running(base) is False


@pytest.mark.parametrize("relative_exe", ["MarathonWorker.exe", "versions/1.2.3/MarathonWorker.exe"])
def test_install_rejects_processes_from_install_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative_exe: str
) -> None:
    from marathon.client import installer

    class AccessDenied(Exception):
        pass

    class NoSuchProcess(Exception):
        pass

    class FakeProcess:
        def __init__(self, info: dict[str, object] | None = None, error: Exception | None = None) -> None:
            self._info = info
            self._error = error

        @property
        def info(self) -> dict[str, object]:
            if self._error is not None:
                raise self._error
            assert self._info is not None
            return self._info

    fake_psutil = types.ModuleType("psutil")
    fake_psutil.AccessDenied = AccessDenied
    fake_psutil.NoSuchProcess = NoSuchProcess
    base = tmp_path / "MarathonWorker"
    process_exe = base / relative_exe
    fake_psutil.process_iter = lambda attrs: iter([
        FakeProcess(error=AccessDenied()),
        FakeProcess(error=NoSuchProcess()),
        FakeProcess({"pid": 981237, "exe": str(process_exe)}),
    ])
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    monkeypatch.setattr(installer.os, "name", "nt")
    ops = FakeInstallerOps()
    source = tmp_path / "source.exe"
    source.write_bytes(b"new-client")

    result = installer.install(
        source, Bootstrap("https://server.example", "", "1.2.3"), base, ops, lambda: False
    )

    assert result == 1
    assert ops.messages == [("Marathon-Worker", "Marathon-Worker läuft bereits. Bitte im Tray-Menü „Beenden“ wählen und den Vorgang erneut starten.", False)]
    assert ops.confirmations == []
    assert ops.scheduled_deletions == []
    assert ops.launches == []


@pytest.mark.parametrize("exit_mode", ["terminate", "kill", "never", "access-denied", "no-such-process"])
def test_stop_installation_processes_uses_bounded_terminate_and_kill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_mode: str
) -> None:
    from marathon.client import installer

    class AccessDenied(Exception):
        pass

    class NoSuchProcess(Exception):
        pass

    class FakeProcess:
        def __init__(self, info: dict[str, object]) -> None:
            self.info = info
            self.ended = False
            self.killed = False

        def terminate(self) -> None:
            if exit_mode == "terminate":
                self.ended = True
            elif exit_mode == "access-denied":
                raise AccessDenied()
            elif exit_mode == "no-such-process":
                raise NoSuchProcess()

        def kill(self) -> None:
            self.killed = True
            if exit_mode == "kill":
                self.ended = True
            elif exit_mode == "access-denied":
                raise AccessDenied()

    process = FakeProcess({"pid": 981237, "exe": str(tmp_path / "MarathonWorker.exe")})
    timeouts = []

    def wait_procs(processes, timeout):
        timeouts.append(timeout)
        if process.ended:
            return [process], []
        return [], list(processes)

    fake_psutil = types.ModuleType("psutil")
    fake_psutil.AccessDenied = AccessDenied
    fake_psutil.NoSuchProcess = NoSuchProcess
    fake_psutil.process_iter = lambda attrs: iter([process])
    fake_psutil.wait_procs = wait_procs
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    monkeypatch.setattr(installer.os, "name", "nt")
    monkeypatch.setattr(installer.os, "getpid", lambda: 10)
    monkeypatch.setattr(installer.os, "getppid", lambda: 11)
    monkeypatch.setattr(installer.sys, "executable", str(tmp_path / "other.exe"))

    result = installer.stop_installation_processes(tmp_path, timeout_s=10)

    assert result is (exit_mode in {"terminate", "kill", "no-such-process"})
    assert process.killed is (exit_mode in {"kill", "never", "access-denied"})
    if exit_mode == "terminate":
        assert timeouts == [10]
    elif exit_mode == "no-such-process":
        assert timeouts == []
    else:
        assert timeouts == [10, 5]


def test_uninstall_process_that_cannot_stop_makes_no_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from marathon.client import installer

    class AccessDenied(Exception):
        pass

    class NoSuchProcess(Exception):
        pass

    class FakeProcess:
        info = {"pid": 981237, "exe": str(tmp_path / "MarathonWorker" / "MarathonWorker.exe")}

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

    process = FakeProcess()
    fake_psutil = types.ModuleType("psutil")
    fake_psutil.AccessDenied = AccessDenied
    fake_psutil.NoSuchProcess = NoSuchProcess
    fake_psutil.process_iter = lambda attrs: iter([process])
    fake_psutil.wait_procs = lambda processes, timeout: ([], list(processes))
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    monkeypatch.setattr(installer.os, "name", "nt")
    monkeypatch.setattr(installer.os, "getpid", lambda: 10)
    monkeypatch.setattr(installer.os, "getppid", lambda: 11)
    monkeypatch.setattr(installer.sys, "executable", str(tmp_path / "other.exe"))
    base = tmp_path / "MarathonWorker"
    save_credentials(base, WorkerCredentials("https://server.example", "worker-1", "secret"))
    ops = FakeInstallerOps()

    assert installer.uninstall(base, ops, lambda: False) == 1
    assert ops.messages == [("Marathon-Worker", "Marathon-Worker ließ sich nicht beenden. Bitte den Vorgang erneut starten.", False)]
    assert ops.confirmations == []
    assert ops.run_entries == ops.uninstall_entries == ops.scheduled_deletions == []
    assert (base / "worker.json").exists()


def test_uninstall_removes_entries_credentials_and_saved_root_cert(tmp_path: Path) -> None:
    from marathon.client.installer import app_key, uninstall, thumbprint_file

    base = tmp_path / "base"
    save_credentials(base, WorkerCredentials("https://server.example", "worker-1", "secret"))
    (base / thumbprint_file).write_text("A" * 40, encoding="utf-8")
    ops = FakeInstallerOps()

    assert uninstall(base, ops, lambda: False) == 0
    assert ops.confirmations == []
    assert ops.removed_thumbprints == ["a" * 40]
    assert ops.run_entries == [(app_key, None)]
    assert ops.uninstall_entries == [(app_key, None)]
    assert not (base / "worker.json").exists()
    assert ops.scheduled_deletions == [base]
    assert ops.messages[-1] == ("Marathon-Worker", "Marathon-Worker wurde entfernt.", False)


@pytest.mark.parametrize("invalid_file", [False, True])
def test_uninstall_uses_pem_thumbprint_when_file_is_missing_or_invalid(
    tmp_path: Path, invalid_file: bool
) -> None:
    from marathon.client.installer import thumbprint_file, uninstall

    pem = ssl.DER_cert_to_PEM_cert(b"marathon-test")
    base = tmp_path / "base"
    base.mkdir()
    if invalid_file:
        (base / thumbprint_file).write_bytes(b"\xff" * 40)
    ops = FakeInstallerOps(confirm_results=[True, True])
    assert uninstall(base, ops, lambda: False, pem) == 0
    assert ops.confirmations == []
    assert ops.removed_thumbprints == [hashlib.sha1(b"marathon-test").hexdigest()]


def test_uninstall_without_thumbprint_skips_certificate_question(tmp_path: Path) -> None:
    from marathon.client.installer import uninstall

    ops = FakeInstallerOps()
    assert uninstall(tmp_path / "base", ops, lambda: False) == 0
    assert ops.confirmations == []
    assert ops.removed_thumbprints == []


def test_uninstall_root_cert_failure_reports_error_and_continues(tmp_path: Path) -> None:
    from marathon.client.installer import uninstall, thumbprint_file

    base = tmp_path / "base"
    base.mkdir()
    (base / thumbprint_file).write_text("b" * 40, encoding="utf-8")
    ops = FakeInstallerOps(remove_result=False)

    assert uninstall(base, ops, lambda: False) == 0
    assert ops.removed_thumbprints == ["b" * 40]
    assert ("Marathon-Worker", "Stammzertifikat konnte nicht entfernt werden.", False) in ops.messages
    assert ops.scheduled_deletions == [base]


def test_uninstall_does_not_ask_for_confirmation(tmp_path: Path) -> None:
    from marathon.client.installer import uninstall

    ops = FakeInstallerOps()
    assert uninstall(tmp_path / "base", ops, lambda: True) == 0
    assert ops.confirmations == []
    assert ops.scheduled_deletions == [tmp_path / "base"]


def test_module_imports_on_linux_without_calling_windows_ops() -> None:
    module = importlib.import_module("marathon.client.installer")
    assert callable(module.windows_ops)
    if sys.platform != "win32":
        assert module.__name__ == "marathon.client.installer"


def test_windows_remove_root_cert_uses_mocked_subprocess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    from marathon.client import installer

    calls: list[tuple[list[str], dict[str, object]]] = []
    results = [types.SimpleNamespace(returncode=0), types.SimpleNamespace(returncode=1), OSError("missing")]

    def fake_run(args: list[str], **kwargs: object) -> object:
        calls.append((args, kwargs))
        result = results.pop(0)
        if isinstance(result, OSError):
            raise result
        return result

    fake_subprocess = types.ModuleType("subprocess")
    fake_subprocess.CREATE_NO_WINDOW = 0x08000000
    fake_subprocess.TimeoutExpired = type("TimeoutExpired", (Exception,), {})
    fake_subprocess.run = fake_run
    fake_winreg = types.ModuleType("winreg")
    fake_ctypes = types.ModuleType("ctypes")
    fake_ctypes.windll = types.SimpleNamespace(user32=object())
    monkeypatch.setitem(sys.modules, "subprocess", fake_subprocess)
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)

    ops = installer.windows_ops()
    assert ops.remove_root_cert("a" * 40) is True
    assert ops.remove_root_cert("b" * 40) is False
    assert ops.remove_root_cert("c" * 40) is False
    assert calls[0] == (
        ["certutil", "-user", "-delstore", "Root", "a" * 40],
        {"timeout": 120, "capture_output": True, "creationflags": fake_subprocess.CREATE_NO_WINDOW},
    )
    assert len(calls) == 3


def test_windows_schedule_delete_uses_validated_environment_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import types

    from marathon.client import installer

    calls: list[tuple[list[str], dict[str, object]]] = []
    fake_subprocess = types.ModuleType("subprocess")
    fake_subprocess.CREATE_NO_WINDOW = 0x08000000
    fake_subprocess.DETACHED_PROCESS = 0x00000008
    fake_subprocess.CREATE_NEW_PROCESS_GROUP = 0x00000200
    fake_subprocess.Popen = lambda args, **kwargs: calls.append((args, kwargs))

    fake_winreg = types.ModuleType("winreg")
    fake_winreg.HKEY_CURRENT_USER = object()
    fake_winreg.KEY_SET_VALUE = 2
    fake_winreg.REG_DWORD = 4
    fake_winreg.REG_SZ = 1

    fake_ctypes = types.ModuleType("ctypes")
    fake_ctypes.windll = types.SimpleNamespace(user32=object())
    monkeypatch.setitem(sys.modules, "subprocess", fake_subprocess)
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)

    monkeypatch.setenv("MARATHON_TEST_KEEP", "preserved")
    monkeypatch.setattr(installer.os, "getpid", lambda: 4321)
    monkeypatch.setattr(installer.os, "getppid", lambda: 8765)
    ops = installer.windows_ops()
    install_dir = tmp_path / "profile&%name" / "MarathonWorker"
    install_dir.mkdir(parents=True)
    ops.schedule_delete(install_dir)

    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[:6] == [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-EncodedCommand",
    ]
    assert len(args) == 7
    assert all('"' not in argument for argument in args)
    assert "cmd" not in args
    script = base64.b64decode(args[6]).decode("utf-16le")
    assert "$env:MARATHON_DELETE_PATH" in script
    assert "$env:MARATHON_DELETE_PID" in script
    assert "$env:MARATHON_DELETE_PARENT_PID" in script
    assert script.count("$attempt -lt 60") == 2
    assert script.count("Start-Sleep -Seconds 1") == 2
    assert "Remove-Item -LiteralPath $env:MARATHON_DELETE_PATH -Recurse -Force -ErrorAction SilentlyContinue" in script
    assert "Test-Path -LiteralPath $env:MARATHON_DELETE_PATH" in script
    assert str(install_dir) not in script
    assert kwargs["env"]["MARATHON_DELETE_PATH"] == str(install_dir)
    assert kwargs["env"]["MARATHON_DELETE_PID"] == "4321"
    assert kwargs["env"]["MARATHON_DELETE_PARENT_PID"] == "8765"
    assert kwargs["env"]["MARATHON_TEST_KEEP"] == "preserved"
    assert kwargs["close_fds"] is True
    assert kwargs["creationflags"] == (
        fake_subprocess.DETACHED_PROCESS
        | fake_subprocess.CREATE_NEW_PROCESS_GROUP
        | fake_subprocess.CREATE_NO_WINDOW
    )

    with pytest.raises(ValueError):
        ops.schedule_delete(tmp_path / "NotMarathonWorker")
    with pytest.raises(ValueError):
        ops.schedule_delete(Path("MarathonWorker"))
    monkeypatch.setattr(installer.os, "getpid", lambda: "4321")
    with pytest.raises(ValueError):
        ops.schedule_delete(install_dir)
    assert len(calls) == 1

