"""Tests for the Windows production installer."""

# IMPORTS
import subprocess
import sys
import threading
import time
from pathlib import Path, PureWindowsPath
from types import ModuleType

import pytest

from marathon.prod import windows


# FUNC
def _target(tmp_path: Path) -> Path:
    target = tmp_path / "Marathon"
    config_dir = target / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "marathon.toml").write_text(
        'host = "0.0.0.0"\nport = 8765\n\n[proxy]\npublic_url = "https://marathon.example"\n',
        encoding="utf-8",
    )
    return target


class FakeRegistry:
    def __init__(self, *, fail_set: bool = False, fail_delete: bool = False) -> None:
        self.values: dict[str, str] = {}
        self.calls: list[tuple[str, str, str | None]] = []
        self.fail_set = fail_set
        self.fail_delete = fail_delete

    def set_run_value(self, name: str, command: str) -> None:
        self.calls.append(("set", name, command))
        if self.fail_set:
            raise OSError("registry write failed")
        self.values[name] = command

    def delete_run_value(self, name: str) -> None:
        self.calls.append(("delete", name, None))
        if self.fail_delete:
            raise OSError("registry delete failed")
        self.values.pop(name, None)


def _commands(target: Path) -> list[list[str]]:
    python = str(target / ".tools" / "python" / "python.exe")
    return [
        [python, str(target / "build.py"), "--install"],
        [python, "-m", "marathon.prod.windows", "--first-start"],
        [python, str(target / "build.py"), "--client"],
    ]


# TESTS
def test_install_success_runs_steps_in_order_and_starts_tray(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = _target(tmp_path)
    config_path = target / "config" / "marathon.toml"
    config_path.write_text('host = "0.0.0.0"\nport = 8765\n\n[proxy]\npublic_url = "https://config.example"\n', encoding="utf-8")
    calls: list[tuple[list[str], float, Path | None]] = []
    tray_calls: list[tuple[list[str], Path]] = []
    registry = FakeRegistry()

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append((command, timeout, cwd))
        return 0

    def start_tray(command: list[str], cwd: Path) -> None:
        tray_calls.append((command, cwd))

    result = windows.install(
        target,
        "https://marathon.example",
        remove_target_on_failure=False,
        runner=runner,
        start_tray=start_tray,
        registry=registry,
        http_get=lambda url, timeout: 200 if url == "http://127.0.0.1:8765/api/v1/health" and timeout <= 3 else 500,
        health_timeout_s=0.1,
        health_poll_s=0.005,
    )

    assert result == 0
    assert [call[0] for call in calls] == _commands(target)
    assert [call[1:] for call in calls] == [(1800, target), (300, target), (1800, target)]
    expected_registry = windows.tray_command(target)
    assert registry.calls == [("set", windows.run_value_name, expected_registry)]
    assert registry.values == {windows.run_value_name: expected_registry}
    assert tray_calls == [(
        [str(target / ".tools" / "python" / "pythonw.exe"), str(target / "run.py"), "--tray"],
        target,
    )]
    assert capsys.readouterr().out.splitlines() == [
        "Marathon läuft: https://marathon.example",
        f"Admin-Code: {target / 'marathon.cmd'} admin-code",
    ]


@pytest.mark.parametrize(("failed_step", "remove_target", "has_pid"), [
    (1, False, False),
    (3, True, True),
    (4, False, False),
])
def test_install_failure_rolls_back_only_applicable_state(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    failed_step: int,
    remove_target: bool,
    has_pid: bool,
) -> None:
    target = _target(tmp_path)
    pg_data = target / ".data" / "postgres"
    pg_data.mkdir(parents=True)
    if has_pid:
        (pg_data / "postmaster.pid").write_text("123", encoding="utf-8")
    calls: list[list[str]] = []
    registry = FakeRegistry(fail_set=failed_step == 4)

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append(command)
        if len([item for item in calls if item in _commands(target)]) == failed_step:
            if failed_step == 3 and has_pid:
                (pg_data / "postmaster.pid").write_text("123", encoding="utf-8")
            return 17
        return 0

    result = windows.install(
        target,
        "https://marathon.example",
        remove_target_on_failure=remove_target,
        runner=runner,
        start_tray=lambda *_args: None,
        registry=registry,
        http_get=lambda *_args: 200,
        health_timeout_s=0.01,
    )

    assert result == 1
    assert capsys.readouterr().out.splitlines()[0].startswith("Installation fehlgeschlagen:")
    stop_commands = [command for command in calls if command and command[0].endswith("pg_ctl.exe")]
    assert len(stop_commands) == int(has_pid)
    if has_pid:
        assert stop_commands[0] == [
            str(target / ".tools" / "postgres" / "bin" / "pg_ctl.exe"),
            "stop", "-D", str(pg_data), "-m", "fast", "-w", "-t", "30",
        ]
    assert (target.exists()) is (not remove_target)
    assert [call[0] for call in registry.calls] == (["set"] if failed_step == 4 else [])


@pytest.mark.parametrize("failure", ["timeout", "interrupt"])
def test_install_timeout_and_keyboard_interrupt_roll_back(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], failure: str
) -> None:
    target = _target(tmp_path)
    registry = FakeRegistry()

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, timeout)
        raise KeyboardInterrupt

    assert windows.install(
        target,
        "https://marathon.example",
        remove_target_on_failure=True,
        runner=runner,
        registry=registry,
    ) == 1
    output = capsys.readouterr().out.splitlines()
    assert output[0] == (
        "Installation fehlgeschlagen: abgebrochen" if failure == "interrupt"
        else output[0]
    )
    assert output[0].startswith("Installation fehlgeschlagen:")
    assert not target.exists()
    assert registry.calls == []


def test_install_continues_rollback_after_registry_and_postgres_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = _target(tmp_path)
    pg_data = target / ".data" / "postgres"
    pg_data.mkdir(parents=True)
    (pg_data / "postmaster.pid").write_text("123", encoding="utf-8")
    registry = FakeRegistry(fail_delete=True)
    calls: list[list[str]] = []

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append(command)
        return 0

    def fail_start(*_args: object) -> None:
        raise OSError("tray start failed")

    assert windows.install(
        target,
        "https://marathon.example",
        remove_target_on_failure=True,
        runner=runner,
        start_tray=fail_start,
        registry=registry,
    ) == 1
    output = capsys.readouterr().out.splitlines()
    assert any(line.startswith("Rückbau unvollständig:") for line in output)
    assert any(command and command[0].endswith("pg_ctl.exe") for command in calls)
    assert not target.exists()


@pytest.mark.parametrize("health_mode", ["never", "late", "exception"])
def test_install_health_failure_finishes_without_rollback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    health_mode: str,
) -> None:
    target = _target(tmp_path)
    registry = FakeRegistry()
    calls: list[list[str]] = []

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append(command)
        return 0

    def http_get(_url: str, _timeout: float) -> int:
        if health_mode == "exception":
            raise OSError("offline")
        if health_mode == "late":
            time.sleep(0.03)
            return 200
        return 503

    started = time.monotonic()
    result = windows.install(
        target,
        "https://marathon.example",
        remove_target_on_failure=True,
        runner=runner,
        start_tray=lambda *_args: None,
        registry=registry,
        http_get=http_get,
        health_timeout_s=0.01,
        health_poll_s=0.002,
    )
    elapsed = time.monotonic() - started

    assert result == 0
    assert elapsed < 0.2
    assert capsys.readouterr().out.splitlines() == [
        "Tray gestartet, Server noch nicht erreichbar – Log: " + str(target / ".data" / "run.log")
    ]
    assert target.exists()
    assert registry.values
    assert not any(command and command[0].endswith("pg_ctl.exe") for command in calls)


def _fake_run(monkeypatch: pytest.MonkeyPatch, serve: object) -> None:
    module = ModuleType("run")
    module.serve = serve  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "run", module)


def test_first_start_stops_serve_after_root_certificate_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cert = tmp_path / ".cert" / "caddy" / "pki" / "authorities" / "local" / "root.crt"

    def serve(*, stop_event: threading.Event) -> int:
        cert.parent.mkdir(parents=True)
        cert.write_text("certificate", encoding="utf-8")
        stop_event.wait(1)
        return 0

    _fake_run(monkeypatch, serve)
    assert windows.first_start(tmp_path, cert_timeout_s=0.2, stop_timeout_s=0.2, poll_s=0.002) == 0


def test_first_start_fails_if_serve_exits_before_certificate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fake_run(monkeypatch, lambda **_kwargs: 0)
    assert windows.first_start(tmp_path, cert_timeout_s=0.1, poll_s=0.002) == 1
    assert capsys.readouterr().out.strip() == "Erststart beendet, bevor das Stammzertifikat erstellt war"


def test_first_start_certificate_timeout_stops_serve_within_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    finished = threading.Event()

    def serve(*, stop_event: threading.Event) -> int:
        stop_event.wait(1)
        time.sleep(0.04)
        finished.set()
        return 0

    _fake_run(monkeypatch, serve)
    started = time.monotonic()
    assert windows.first_start(tmp_path, cert_timeout_s=0.03, stop_timeout_s=0.15, poll_s=0.002) == 1
    elapsed = time.monotonic() - started
    assert finished.is_set()
    assert elapsed < 0.03 + 0.15 + 0.02
    assert capsys.readouterr().out.strip() == "Stammzertifikat nach 0.03 s nicht erstellt"


def test_first_start_bounds_shutdown_when_serve_ignores_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    release = threading.Event()
    finished = threading.Event()
    cert = tmp_path / ".cert" / "caddy" / "pki" / "authorities" / "local" / "root.crt"

    def serve(*, stop_event: threading.Event) -> int:
        cert.parent.mkdir(parents=True)
        cert.write_text("certificate", encoding="utf-8")
        release.wait(1)
        finished.set()
        return 0

    _fake_run(monkeypatch, serve)
    started = time.monotonic()
    assert windows.first_start(tmp_path, cert_timeout_s=0.2, stop_timeout_s=0.03, poll_s=0.002) == 1
    assert time.monotonic() - started < 0.2
    assert capsys.readouterr().out.strip() == "Erststart endet nicht innerhalb von 0.03 s"
    release.set()
    assert finished.wait(0.2)


def test_tray_command_and_marathon_cmd_match_contract(tmp_path: Path) -> None:
    target = tmp_path / "Program Files" / "Marathon"
    win_target = PureWindowsPath(target)
    expected = f'"{win_target / ".tools" / "python" / "pythonw.exe"}" "{win_target / "run.py"}" --tray'
    assert windows.tray_command(target) == expected
    command_file = Path(__file__).parents[1] / "marathon.cmd"
    assert command_file.read_text(encoding="utf-8").splitlines() == ['@"%~dp0.tools\\python\\python.exe" "%~dp0run.py" %*']


def test_main_first_start_uses_current_working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Path] = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(windows, "first_start", lambda root: calls.append(root) or 7)
    assert windows.main(["--first-start"]) == 7
    assert calls == [tmp_path]



def test_default_start_tray_detaches_with_expected_handles_and_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def popen(command: list[str], **kwargs: object) -> None:
        calls.append((command, kwargs))

    monkeypatch.setattr(subprocess, "Popen", popen)
    target = tmp_path / "Marathon"
    command = ["pythonw.exe", "run.py", "--tray"]
    windows._default_start_tray(command, target)

    assert calls == [(
        command,
        {
            "cwd": target,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "creationflags": 0x00000008 | 0x00000200,
        },
    )]
