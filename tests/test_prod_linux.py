"""Tests for the Linux production installer."""

# IMPORTS
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from marathon.prod.linux import (
    already_installed_text,
    cli_text,
    install,
    installer_header,
    unit_text,
)


# STATIC
UNIT_TEMPLATE = """[Unit]
Description=Marathon
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=marathon
Group=marathon
WorkingDirectory={root}
ExecStart={root}/.tools/python/bin/python3 {root}/run.py
ExecReload=/bin/kill -HUP $MAINPID
KillSignal=SIGINT
KillMode=mixed
TimeoutStopSec=180
Restart=on-failure
RestartSec=5
AmbientCapabilities=CAP_NET_BIND_SERVICE
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
"""
HELP_TEXT = """Befehle (mit sudo):
  status               Zustand des Dienstes anzeigen
  start                Dienst starten
  stop                 Server und Datenbank beenden
  restart              Server sauber neu starten; die Datenbank läuft weiter
  logs                 Laufende Ausgabe des Dienstes anzeigen
  admin-code           Einmal-Code für die Admin-Anmeldung ausgeben (15 Minuten gültig)
  test-dummy-code      Einmal-Code für den Test-Dummy ausgeben (15 Minuten gültig)
  root-ca              Stammzertifikat des mitgelieferten Proxys ausgeben (für [prod_client] in Dev)
  mail-test <adresse>  Testmail senden
  help                 Diese Übersicht anzeigen
"""


# FUNC
def _write_tool(directory: Path, name: str, contents: str) -> Path:
    """Create an executable test command."""
    path = directory / name
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)
    return path


def _make_run_file(path: Path, root: Path, systemd_dir: Path, setup_exit: int = 0) -> tuple[Path, Path]:
    """Create a runnable installer with a tiny nested Python archive."""
    payload = path.parent / "payload"
    python_file = payload / ".build" / "python.tar.gz"
    executable = payload / "python" / "bin" / "python3"
    executable.parent.mkdir(parents=True)
    executable.write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$*\" > \"$MARATHON_ARGS\"\nexit \"$MARATHON_SETUP_EXIT\"\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    python_file.parent.mkdir(parents=True)
    with tarfile.open(python_file, "w:gz") as archive:
        archive.add(executable.parent.parent, arcname="python")
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        archive.add(payload, arcname=".")
    path.write_bytes(installer_header(root, systemd_dir).encode() + output.getvalue())
    return path, executable


def _install_source(path: Path, host: str = "0.0.0.0") -> Path:
    """Create the minimal source tree needed by the installer."""
    (path / "config").mkdir(parents=True)
    (path / "config" / "marathon.toml").write_text(
        f'host = "{host}"\nport = 8765\n\n[proxy]\npublic_url = "https://marathon.example"\n',
        encoding="utf-8",
    )
    return path


def _runner(calls: list[tuple[list[str], float, Path | None]], user_exists: bool = True):
    """Return a successful fake command runner."""
    def run(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append((command, timeout, cwd))
        if command == ["id", "-u", "marathon"]:
            return 0 if user_exists else 1
        return 0
    return run


# TESTS
def test_unit_text_matches_specification() -> None:
    assert unit_text() == UNIT_TEMPLATE.format(root="/opt/marathon")
    assert unit_text(Path("/srv/marathon")) == UNIT_TEMPLATE.format(root="/srv/marathon")


def test_cli_runs_documented_commands_and_handles_help_unknown_and_non_root(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    for name in ("systemctl", "journalctl", "runuser"):
        _write_tool(
            bin_dir,
            name,
            '#!/bin/sh\nprintf "%s|%s|%s\\n" "' + name + '" "$*" "$PWD" >> "$MARATHON_LOG"\n',
        )
    _write_tool(bin_dir, "id", '#!/bin/sh\nprintf "%s\\n" "$MARATHON_UID"\n')
    script = tmp_path / "marathon"
    cli_root = tmp_path / "srv-marathon"
    cli_root.mkdir()
    script.write_text(cli_text(cli_root), encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "MARATHON_LOG": str(log), "MARATHON_UID": "0"}

    expected = {
        "status": f"systemctl|status marathon|{cli_root}",
        "start": f"systemctl|start marathon|{cli_root}",
        "stop": f"systemctl|stop marathon|{cli_root}",
        "restart": f"systemctl|reload marathon|{cli_root}",
        "logs": f"journalctl|-u marathon -f|{cli_root}",
        "admin-code": f"runuser|-u marathon -- {cli_root}/.tools/python/bin/python3 {cli_root}/run.py admin-code|{cli_root}",
        "test-dummy-code": f"runuser|-u marathon -- {cli_root}/.tools/python/bin/python3 {cli_root}/run.py test-dummy-code|{cli_root}",
        "root-ca": f"runuser|-u marathon -- {cli_root}/.tools/python/bin/python3 {cli_root}/run.py root-ca|{cli_root}",
        "mail-test person@example.com": f"runuser|-u marathon -- {cli_root}/.tools/python/bin/python3 {cli_root}/run.py mail-test person@example.com|{cli_root}",
    }
    for command, expected_line in expected.items():
        log.unlink(missing_ok=True)
        result = subprocess.run(["sh", str(script), *command.split()], env=env, text=True, capture_output=True)
        assert result.returncode == 0
        assert log.read_text(encoding="utf-8").splitlines() == [expected_line]

    for args in ([], ["help"]):
        result = subprocess.run(["sh", str(script), *args], env={**env, "MARATHON_UID": "1000"}, text=True, capture_output=True)
        assert result.returncode == 0
        assert result.stdout == HELP_TEXT
    result = subprocess.run(["sh", str(script), "nonesuch"], env=env, text=True, capture_output=True)
    assert result.returncode == 2
    assert result.stdout == 'Unbekannter Befehl: nonesuch – „marathon help“ zeigt alle Befehle\n'
    log.unlink(missing_ok=True)
    result = subprocess.run(["sh", str(script), "status"], env={**env, "MARATHON_UID": "1000"}, text=True, capture_output=True)
    assert result.returncode == 1
    assert result.stdout == "Bitte mit sudo ausführen: sudo marathon status\n"
    assert not log.exists()


def test_installer_header_extracts_payload_and_cleans_temp_directory(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "systemd"
    systemd_dir.mkdir()
    root = tmp_path / "installed"
    run_file, _ = _make_run_file(tmp_path / "installer.run", root, systemd_dir)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_tool(bin_dir, "id", '#!/bin/sh\nprintf "0\\n"\n')
    _write_tool(bin_dir, "uname", '#!/bin/sh\nprintf "x86_64\\n"\n')
    args_file = tmp_path / "args"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "MARATHON_ARGS": str(args_file), "MARATHON_SETUP_EXIT": "0"}

    result = subprocess.run(["sh", str(run_file)], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    arguments = args_file.read_text(encoding="utf-8").strip().split()
    assert arguments[:2] == ["-m", "marathon.prod.setup"]
    assert arguments[2] == "--source"
    setup_dir = Path(arguments[3])
    assert setup_dir.parent == tmp_path and setup_dir.name.startswith("marathon-setup.")
    assert arguments[4:] == ["--root", str(root)]
    assert not list(tmp_path.glob("marathon-setup.*"))



def test_installer_header_checks_preconditions_in_spec_order(tmp_path: Path) -> None:
    cases = [
        ("not-root", "1000", "aarch64", False, False, "Bitte mit sudo ausführen: sudo sh installer.run\n"),
        ("wrong-arch", "0", "aarch64", False, False, "Nur für x86_64-Linux\n"),
        ("no-systemd", "0", "x86_64", False, True, "systemd fehlt – Marathon braucht systemd\n"),
        ("installed", "0", "x86_64", True, True, "Marathon ist bereits installiert unter "),
    ]
    for name, uid, arch, systemd_exists, root_exists, expected in cases:
        case_dir = tmp_path / name
        case_dir.mkdir()
        systemd_dir = case_dir / "systemd"
        if systemd_exists:
            systemd_dir.mkdir()
        root = case_dir / "installed"
        if root_exists:
            root.mkdir()
        run_file, _ = _make_run_file(case_dir / "installer.run", root, systemd_dir)
        bin_dir = case_dir / "bin"
        bin_dir.mkdir()
        _write_tool(bin_dir, "id", '#!/bin/sh\nprintf "%s\\n" "$MARATHON_UID"\n')
        _write_tool(bin_dir, "uname", '#!/bin/sh\nprintf "%s\\n" "$MARATHON_ARCH"\n')
        args_file = case_dir / "args"
        result = subprocess.run(
            ["sh", str(run_file)],
            env={
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "MARATHON_UID": uid,
                "MARATHON_ARCH": arch,
                "MARATHON_ARGS": str(args_file),
                "MARATHON_SETUP_EXIT": "0",
            },
            text=True,
            capture_output=True,
        )
        assert result.returncode == 1
        assert expected in result.stdout
        assert not args_file.exists()
        assert not list(case_dir.glob("marathon-setup.*"))


def test_installer_header_rejects_existing_root_without_unpacking(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "systemd"
    systemd_dir.mkdir()
    root = tmp_path / "installed"
    root.mkdir()
    run_file, _ = _make_run_file(tmp_path / "installer.run", root, systemd_dir)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_tool(bin_dir, "id", '#!/bin/sh\nprintf "0\\n"\n')
    _write_tool(bin_dir, "uname", '#!/bin/sh\nprintf "x86_64\\n"\n')
    args_file = tmp_path / "args"
    result = subprocess.run(
        ["sh", str(run_file)],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "MARATHON_ARGS": str(args_file), "MARATHON_SETUP_EXIT": "0"},
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1
    assert already_installed_text.format(root=root) in result.stdout
    assert not args_file.exists()


def test_installer_header_cleans_temp_directory_when_setup_fails(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "systemd"
    systemd_dir.mkdir()
    root = tmp_path / "installed"
    run_file, _ = _make_run_file(tmp_path / "installer.run", root, systemd_dir, setup_exit=7)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_tool(bin_dir, "id", '#!/bin/sh\nprintf "0\\n"\n')
    _write_tool(bin_dir, "uname", '#!/bin/sh\nprintf "x86_64\\n"\n')
    args_file = tmp_path / "args"
    result = subprocess.run(
        ["sh", str(run_file)],
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "MARATHON_ARGS": str(args_file), "MARATHON_SETUP_EXIT": "7"},
        text=True,
        capture_output=True,
    )
    assert result.returncode == 7
    assert not list(tmp_path.glob("marathon-setup.*"))


def test_install_success_orders_commands_and_preserves_existing_user(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "root"
    source = _install_source(tmp_path / "source")
    unit = tmp_path / "marathon.service"
    cli = tmp_path / "marathon"
    calls: list[tuple[list[str], float, Path | None]] = []
    status = install(
        source,
        root=root,
        unit_path=unit,
        cli_path=cli,
        runner=_runner(calls, user_exists=True),
        http_get=lambda url, timeout: 200,
    )
    assert status == 0
    assert [call[0] for call in calls] == [
        ["id", "-u", "marathon"],
        ["chown", "-R", "marathon:marathon", str(root)],
        ["runuser", "-u", "marathon", "--", str(root / ".tools/python/bin/python3"), str(root / "build.py"), "--install"],
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "--now", "marathon"],
    ]
    assert calls[2][1:] == (1800, root)
    assert all(call[1] == 120 for call in (calls[0], calls[1], calls[3], calls[4]))
    assert unit.read_text(encoding="utf-8") == unit_text(root)
    assert cli.read_text(encoding="utf-8") == cli_text(root)
    assert unit.stat().st_mode & 0o777 == 0o644
    assert cli.stat().st_mode & 0o777 == 0o755
    assert root.is_dir()
    assert "Marathon läuft: https://marathon.example" in capsys.readouterr().out
    assert not any(command[:1] in (["useradd"], ["userdel"]) for command, _, _ in calls)


def test_install_timeout_rolls_back_and_continues_after_rollback_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "root"
    source = _install_source(tmp_path / "source")
    unit = tmp_path / "marathon.service"
    cli = tmp_path / "marathon"
    calls: list[list[str]] = []

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append(command)
        if command == ["id", "-u", "marathon"]:
            return 1
        if command == ["systemctl", "enable", "--now", "marathon"]:
            raise subprocess.TimeoutExpired(command, timeout)
        if command == ["systemctl", "disable", "--now", "marathon"]:
            raise subprocess.TimeoutExpired(command, timeout)
        return 0

    assert install(source, root=root, unit_path=unit, cli_path=cli, runner=runner) == 1
    assert ["systemctl", "daemon-reload"] in calls
    assert ["userdel", "marathon"] in calls
    output = capsys.readouterr().out
    assert "Installation fehlgeschlagen: systemctl enable" in output
    assert "Rückbau unvollständig: systemctl disable" in output
    assert not root.exists()


def test_install_keyboard_interrupt_during_runuser_rolls_back(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "root"
    source = _install_source(tmp_path / "source")
    unit = tmp_path / "marathon.service"
    cli = tmp_path / "marathon"
    calls: list[list[str]] = []

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append(command)
        if command == ["id", "-u", "marathon"]:
            return 1
        if command[:2] == ["runuser", "-u"]:
            raise KeyboardInterrupt
        return 0

    assert install(source, root=root, unit_path=unit, cli_path=cli, runner=runner) == 1
    assert calls[-1] == ["userdel", "marathon"]
    assert not any(command[:1] == ["systemctl"] for command in calls)
    assert not root.exists() and not unit.exists() and not cli.exists()
    assert "Installation fehlgeschlagen: abgebrochen" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("host", "responses", "expected_host", "expected_status"),
    [
        ("0.0.0.0", [OSError("down")], "127.0.0.1", "Dienst gestartet, aber noch nicht erreichbar"),
        ("::", [503, 200], "127.0.0.1", "Marathon läuft: https://marathon.example"),
        ("localhost", [200], "localhost", "Marathon läuft: https://marathon.example"),
    ],
)
def test_install_health_wait_handles_unavailable_late_and_configured_hosts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    host: str,
    responses: list[object],
    expected_host: str,
    expected_status: str,
) -> None:
    root = tmp_path / "root"
    source = _install_source(tmp_path / "source", host)
    calls: list[tuple[list[str], float, Path | None]] = []
    urls: list[tuple[str, float]] = []
    pending = iter(responses)

    def http_get(url: str, timeout: float) -> int:
        urls.append((url, timeout))
        response = next(pending, OSError("down"))
        if isinstance(response, BaseException):
            raise response
        return int(response)

    status = install(
        source,
        root=root,
        unit_path=tmp_path / "service",
        cli_path=tmp_path / "cli",
        runner=_runner(calls),
        http_get=http_get,
        health_timeout_s=0.025,
        health_poll_s=0.001,
    )
    assert status == 0
    assert urls
    assert urls[0] == (f"http://{expected_host}:8765/api/v1/health", 3.0)
    output = capsys.readouterr().out
    assert expected_status in output
    assert root.exists()
    assert not any(command[0] == "systemctl" and command[1:3] == ["disable", "--now"] for command, _, _ in calls)


def test_failed_rename_does_not_remove_preexisting_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "root"
    root.mkdir()
    marker = root / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    source = tmp_path / "missing-source"
    calls: list[tuple[list[str], float, Path | None]] = []

    assert install(
        source,
        root=root,
        unit_path=tmp_path / "service",
        cli_path=tmp_path / "cli",
        runner=_runner(calls),
    ) == 1

    assert marker.read_text(encoding="utf-8") == "keep"
    assert "Installation fehlgeschlagen" in capsys.readouterr().out


@pytest.mark.parametrize("failure_stage", ["success", "before_unit", "after_write"])
def test_install_failure_preserves_preexisting_service_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    failure_stage: str,
) -> None:
    root = tmp_path / "root"
    source = _install_source(tmp_path / "source")
    unit = tmp_path / "marathon.service"
    cli = tmp_path / "marathon"
    unit.write_text("foreign unit\n", encoding="utf-8")
    cli.write_text("foreign command\n", encoding="utf-8")
    calls: list[list[str]] = []

    def runner(command: list[str], timeout: float, cwd: Path | None) -> int:
        calls.append(command)
        if command == ["id", "-u", "marathon"]:
            return 1 if failure_stage == "before_unit" else 0
        if command[:2] == ["runuser", "-u"] and failure_stage == "before_unit":
            return 9
        if command == ["systemctl", "daemon-reload"] and failure_stage == "after_write":
            return 9
        return 0

    status = install(
        source,
        root=root,
        unit_path=unit,
        cli_path=cli,
        runner=runner,
        http_get=lambda url, timeout: 200,
    )

    if failure_stage == "success":
        assert status == 0
        assert unit.read_text(encoding="utf-8") == unit_text(root)
        assert cli.read_text(encoding="utf-8") == cli_text(root)
        assert root.exists()
        assert "Marathon läuft: https://marathon.example" in capsys.readouterr().out
    elif failure_stage == "before_unit":
        assert status == 1
        assert unit.read_text(encoding="utf-8") == "foreign unit\n"
        assert cli.read_text(encoding="utf-8") == "foreign command\n"
        assert not root.exists()
        assert ["userdel", "marathon"] in calls
        assert not any(command[:1] == ["systemctl"] for command in calls)
        output = capsys.readouterr().out
        assert "Installation fehlgeschlagen: runuser" in output
        assert "Rückbau unvollständig" not in output
    else:
        assert status == 1
        assert not unit.exists() and not cli.exists() and not root.exists()
        assert calls.count(["systemctl", "daemon-reload"]) == 2
        assert not any(command == ["systemctl", "disable", "--now", "marathon"] for command in calls)
        assert "Installation fehlgeschlagen: systemctl daemon-reload" in capsys.readouterr().out
