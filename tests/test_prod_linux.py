"""Tests for the Linux production installer."""

# IMPORTS
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from marathon.prod import linux

from marathon.prod.linux import (
    already_installed_text,
    cli_text,
    install,
    installer_header,
    unit_text,
)

from marathon.prod.mount_helper import helper_text, sudoers_text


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
  root-ca              Stammzertifikat des mitgelieferten Proxys ausgeben
  mail-test <adresse>  Testmail senden
  help                 Diese Übersicht anzeigen
"""


APT = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get"]
PACKAGE_HINT = "Hinweis: {} fehlt – Freigaben der Dateiserver sind erst danach erreichbar. Nachinstallieren: {}"
SUDO_HINT = (
    "Hinweis: sudo fehlt – Freigaben der Dateiserver lassen sich erst danach einhängen. "
    "sudo installieren und die Einrichtung erneut ausführen."
)
NOT_REACHABLE = "Dienst gestartet, aber noch nicht erreichbar – sudo marathon logs"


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


@pytest.fixture
def share_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    os_release = tmp_path / "os-release"
    os_release.write_text('ID=ubuntu\nID_LIKE="debian"\n', encoding="utf-8")
    real_exists = os.path.exists
    monkeypatch.setattr(
        linux.os.path, "exists",
        lambda path: path not in ("/sbin/mount.cifs", "/usr/sbin/mount.cifs") and real_exists(path),
    )
    return {
        "helper_path": tmp_path / "libexec" / "marathon-mount",
        "sudoers_path": tmp_path / "sudoers.d" / "marathon",
        "share_mount_root": tmp_path / "mnt" / "marathon",
        "os_release_path": os_release,
        "which": lambda name: f"/test/bin/{name}",
    }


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


def test_install_success_orders_commands_and_preserves_existing_user(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], share_options: dict,
) -> None:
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
        **share_options,
    )
    assert status == 0
    assert [call[0] for call in calls] == [
        ["id", "-u", "marathon"],
        ["chown", "-R", "marathon:marathon", str(root)],
        ["runuser", "-u", "marathon", "--", str(root / ".tools/python/bin/python3"), str(root / "build.py"), "--install"],
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "--now", "marathon"],
        ["/test/bin/visudo", "-cf", str(share_options["sudoers_path"].with_suffix(".tmp"))],
    ]
    assert calls[2][1:] == (1800, root)
    assert all(call[1] == 120 for call in (calls[0], calls[1], calls[3], calls[4]))
    assert unit.read_text(encoding="utf-8") == unit_text(root)
    assert cli.read_text(encoding="utf-8") == cli_text(root)
    assert unit.stat().st_mode & 0o777 == 0o644
    assert cli.stat().st_mode & 0o777 == 0o755
    assert root.is_dir()
    assert capsys.readouterr().out.splitlines() == [
        "Marathon läuft: https://marathon.example", "Admin-Code: sudo marathon admin-code",
    ]
    assert not any(command[:1] in (["useradd"], ["userdel"]) for command, _, _ in calls)


def test_install_timeout_rolls_back_and_continues_after_rollback_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], share_options: dict,
) -> None:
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

    assert install(source, root=root, unit_path=unit, cli_path=cli, runner=runner, **share_options) == 1
    assert ["systemctl", "daemon-reload"] in calls
    assert ["userdel", "marathon"] in calls
    output = capsys.readouterr().out
    assert "Installation fehlgeschlagen: systemctl enable" in output
    assert "Rückbau unvollständig: systemctl disable" in output
    assert not root.exists()


def test_install_keyboard_interrupt_during_runuser_rolls_back(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], share_options: dict,
) -> None:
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

    assert install(source, root=root, unit_path=unit, cli_path=cli, runner=runner, **share_options) == 1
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
    share_options: dict,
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
        **share_options,
    )
    assert status == 0
    assert urls
    assert urls[0] == (f"http://{expected_host}:8765/api/v1/health", 3.0)
    output = capsys.readouterr().out
    assert expected_status in output
    assert root.exists()
    assert not any(command[0] == "systemctl" and command[1:3] == ["disable", "--now"] for command, _, _ in calls)


def test_failed_rename_does_not_remove_preexisting_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], share_options: dict,
) -> None:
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
        **share_options,
    ) == 1

    assert marker.read_text(encoding="utf-8") == "keep"
    assert "Installation fehlgeschlagen" in capsys.readouterr().out


@pytest.mark.parametrize("failure_stage", ["success", "before_unit", "after_write"])
def test_install_failure_preserves_preexisting_service_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    share_options: dict,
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
        **share_options,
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


def _install_with_shares(tmp_path: Path, share_options: dict, runner, *, config: bool = True, http_status: int = 200) -> int:
    source = _install_source(tmp_path / "source")
    if not config:
        (source / "config" / "marathon.toml").write_text("[invalid", encoding="utf-8")
    return install(
        source, root=tmp_path / "root", unit_path=tmp_path / "service", cli_path=tmp_path / "cli",
        runner=runner, http_get=lambda url, timeout: http_status, health_timeout_s=0, **share_options,
    )


def test_install_offline_writes_validated_share_files_and_prints_package_hint(tmp_path, share_options, capsys):
    share_options["which"] = lambda name: "/test/bin/visudo" if name == "visudo" else None
    calls = []
    sudoers = share_options["sudoers_path"]
    temp = sudoers.with_suffix(".tmp")

    def runner(command, timeout, cwd):
        calls.append((command, timeout, cwd))
        if command[0] == "/test/bin/visudo":
            assert temp.read_text(encoding="utf-8") == sudoers_text()
            assert temp.stat().st_mode & 0o777 == 0o440
            assert not sudoers.exists()
        if command[:3] == APT:
            return 100
        return 0

    assert _install_with_shares(tmp_path, share_options, runner) == 0
    assert calls[-4:] == [
        (["systemctl", "enable", "--now", "marathon"], 120, None),
        (["/test/bin/visudo", "-cf", str(temp)], 60, None),
        ([*APT, "update"], 600, None),
        ([*APT, "install", "-y", "cifs-utils", "smbclient"], 600, None),
    ]
    helper = share_options["helper_path"]
    assert helper.read_text(encoding="utf-8") == helper_text()
    assert helper.stat().st_mode & 0o777 == 0o755
    assert sudoers.read_text(encoding="utf-8") == sudoers_text()
    assert sudoers.stat().st_mode & 0o777 == 0o440
    assert share_options["share_mount_root"].stat().st_mode & 0o777 == 0o755
    assert not temp.exists()
    assert capsys.readouterr().out.splitlines() == [
        "Marathon läuft: https://marathon.example", "Admin-Code: sudo marathon admin-code",
        PACKAGE_HINT.format("cifs-utils und smbclient", "sudo apt-get install cifs-utils smbclient"),
    ]


@pytest.mark.parametrize(("os_release", "command", "manual"), [
    ('ID=fedora\nID_LIKE="debian"\n', ["dnf", "install", "-y"], "sudo dnf install cifs-utils samba-client"),
    ('ID=derivative\nID_LIKE="suse opensuse"\n', ["zypper", "--non-interactive", "install"],
     "sudo zypper install cifs-utils samba-client"),
    ("ID=other\n", [], "mit dem Paketmanager der Distribution: cifs-utils, smbclient (bzw. samba-client)"),
])
def test_install_selects_package_manager(tmp_path, share_options, capsys, os_release, command, manual):
    share_options["os_release_path"].write_text(os_release, encoding="utf-8")
    share_options["which"] = lambda name: "/test/bin/visudo" if name == "visudo" else None
    calls = []
    assert _install_with_shares(tmp_path, share_options, _runner(calls)) == 0
    package_calls = [call for call in calls if call[0][0] in {"env", "apt-get", "dnf", "zypper"}]
    expected = [([*command, "cifs-utils", "samba-client"], 600, None)] if command else []
    assert package_calls == expected
    client = "samba-client" if command else "smbclient"
    assert capsys.readouterr().out.splitlines()[-1] == PACKAGE_HINT.format(f"cifs-utils und {client}", manual)


@pytest.mark.parametrize("missing", [["cifs-utils"], ["smbclient"]])
def test_unknown_distribution_hint_lists_only_missing_packages(missing):
    command = "mit dem Paketmanager der Distribution: cifs-utils, smbclient (bzw. samba-client)"
    assert linux._share_hint("", missing) == PACKAGE_HINT.format(missing[0], command)



@pytest.mark.parametrize(("release", "installed", "expected"), [
    ("ID=ubuntu\n", "mount.cifs", [*APT, "install", "-y", "cifs-utils", "smbclient"]),
    ("ID=ubuntu\n", "smbclient", [*APT, "install", "-y", "cifs-utils", "smbclient"]),
    ("ID=fedora\n", "smbclient", ["dnf", "install", "-y", "cifs-utils", "samba-client"]),
    ("ID=sles\n", "mount.cifs", ["zypper", "--non-interactive", "install", "cifs-utils", "samba-client"]),
])
def test_package_install_includes_both_specified_packages(tmp_path, share_options, release, installed, expected):
    share_options["os_release_path"].write_text(release, encoding="utf-8")
    commands = []
    linux._prepare_share_packages(
        share_options["os_release_path"], lambda name: "/test/" + name if name == installed else None,
        lambda command, timeout, cwd: commands.append(command) or 1,
    )
    assert commands[-1] == expected


def test_install_rechecks_packages_after_install_even_if_update_times_out(tmp_path, share_options, capsys):
    binaries = {"visudo"}
    calls = []
    share_options["which"] = lambda name: f"/test/bin/{name}" if name in binaries else None

    def runner(command, timeout, cwd):
        calls.append(command)
        if command == [*APT, "update"]:
            raise subprocess.TimeoutExpired(command, timeout)
        if command == [*APT, "install", "-y", "cifs-utils", "smbclient"]:
            binaries.update(("mount.cifs", "smbclient"))
        return 0

    assert _install_with_shares(tmp_path, share_options, runner) == 0
    assert calls[-2:] == [[*APT, "update"], [*APT, "install", "-y", "cifs-utils", "smbclient"]]
    assert "Hinweis:" not in capsys.readouterr().out


@pytest.mark.parametrize("visudo", [None, 1, "timeout"])
def test_install_skips_unavailable_or_invalid_sudoers(tmp_path, share_options, capsys, visudo):
    share_options["which"] = lambda name: None if name == "visudo" and visudo is None else f"/test/bin/{name}"
    calls = []

    def runner(command, timeout, cwd):
        calls.append(command)
        if command[0] == "/test/bin/visudo":
            if visudo == "timeout":
                raise subprocess.TimeoutExpired(command, timeout)
            return visudo
        return 0

    assert _install_with_shares(tmp_path, share_options, runner) == 0
    assert any(command[0] == "/test/bin/visudo" for command in calls) == (visudo is not None)
    sudoers = share_options["sudoers_path"]
    assert not sudoers.exists() and not sudoers.with_suffix(".tmp").exists()
    assert capsys.readouterr().out.splitlines()[-1] == SUDO_HINT


@pytest.mark.parametrize("config", [True, False])
def test_install_prints_both_hints_after_unavailable_health(tmp_path, share_options, capsys, config):
    share_options["which"] = lambda name: "/test/bin/mount.cifs" if name == "mount.cifs" else None
    calls = []
    assert _install_with_shares(tmp_path, share_options, _runner(calls), config=config, http_status=503) == 0
    assert calls[-1] == ([*APT, "install", "-y", "cifs-utils", "smbclient"], 600, None)
    assert capsys.readouterr().out.splitlines() == [
        NOT_REACHABLE, PACKAGE_HINT.format("smbclient", "sudo apt-get install smbclient"), SUDO_HINT,
    ]


@pytest.mark.parametrize("failed_file", ["helper_path", "sudoers_path"])
def test_share_file_write_failure_rolls_back(tmp_path, share_options, capsys, monkeypatch, failed_file):
    path = share_options[failed_file]
    if failed_file == "sudoers_path":
        path = path.with_suffix(".tmp")
    chmod = Path.chmod

    def chmod_failure(target, mode):
        if target == path:
            raise OSError("write denied")
        chmod(target, mode)

    monkeypatch.setattr(Path, "chmod", chmod_failure)
    calls = []
    assert _install_with_shares(tmp_path, share_options, _runner(calls)) == 1
    assert ["systemctl", "disable", "--now", "marathon"] in [command for command, _, _ in calls]
    assert not any(share_options[name].exists() for name in ("helper_path", "sudoers_path", "share_mount_root"))
    assert not share_options["sudoers_path"].with_suffix(".tmp").exists()
    assert not (tmp_path / "root").exists()
    assert capsys.readouterr().out.splitlines()[0].startswith("Installation fehlgeschlagen:")


@pytest.mark.parametrize("interrupt_at", ["visudo", "replace", "apt-get"])
def test_share_step_interrupt_rolls_back(tmp_path, share_options, capsys, monkeypatch, interrupt_at):
    share_options["which"] = lambda name: "/test/bin/visudo" if name == "visudo" else None
    calls = []

    if interrupt_at == "replace":
        replace = os.replace

        def replace_then_interrupt(source, target):
            replace(source, target)
            raise KeyboardInterrupt

        monkeypatch.setattr(linux.os, "replace", replace_then_interrupt)

    def runner(command, timeout, cwd):
        calls.append(command)
        if interrupt_at in command or command[0].endswith(f"/{interrupt_at}"):
            raise KeyboardInterrupt
        return 0

    assert _install_with_shares(tmp_path, share_options, runner) == 1
    assert ["systemctl", "disable", "--now", "marathon"] in calls
    assert not any(share_options[name].exists() for name in ("helper_path", "sudoers_path", "share_mount_root"))
    assert not share_options["sudoers_path"].with_suffix(".tmp").exists()
    assert not (tmp_path / "root").exists()
    assert capsys.readouterr().out.splitlines() == ["Installation fehlgeschlagen: abgebrochen"]


@pytest.mark.parametrize("preexisting", [True, False])
def test_install_rollback_preserves_preexisting_or_nonempty_mount_root(tmp_path, share_options, capsys, preexisting):
    mount_root = share_options["share_mount_root"]
    if preexisting:
        mount_root.mkdir(parents=True)
    marker = mount_root / "share"

    def runner(command, timeout, cwd):
        if command[0] == "/test/bin/visudo":
            if not preexisting:
                marker.mkdir()
            raise KeyboardInterrupt
        return 0

    assert _install_with_shares(tmp_path, share_options, runner) == 1
    assert mount_root.is_dir()
    assert marker.is_dir() == (not preexisting)
    assert capsys.readouterr().out.splitlines() == ["Installation fehlgeschlagen: abgebrochen"]


@pytest.mark.parametrize("binary", ["/sbin/mount.cifs", "/usr/sbin/mount.cifs"])
def test_install_detects_mount_cifs_in_system_directories(tmp_path, share_options, capsys, monkeypatch, binary):
    exists = linux.os.path.exists
    monkeypatch.setattr(linux.os.path, "exists", lambda path: path == binary or exists(path))
    share_options["which"] = lambda name: None if name == "mount.cifs" else f"/test/bin/{name}"
    calls = []
    assert _install_with_shares(tmp_path, share_options, _runner(calls)) == 0
    assert not any(command[0] in ("env", "dnf", "zypper") for command, _, _ in calls)
    assert "Hinweis:" not in capsys.readouterr().out


def test_install_rolls_back_in_documented_order_after_late_failure(tmp_path, share_options, monkeypatch):
    root, unit, cli = (tmp_path / name for name in ("root", "service", "cli"))
    helper = share_options["helper_path"]
    sudoers = share_options["sudoers_path"]
    mount_root = share_options["share_mount_root"]
    share_options["which"] = lambda name: "/test/bin/visudo" if name == "visudo" else None
    actions = []
    unlink, rmdir, rmtree = Path.unlink, Path.rmdir, linux.shutil.rmtree
    rolling_back = False

    def runner(command, timeout, cwd):
        nonlocal rolling_back
        if command == ["id", "-u", "marathon"]:
            return 1
        if command == [*APT, "update"]:
            rolling_back = True
            raise KeyboardInterrupt
        if rolling_back:
            actions.append(tuple(command))
        return 0

    def record_unlink(path, *args, **kwargs):
        if rolling_back and path in (helper, sudoers, unit, cli):
            actions.append(("unlink", path))
        return unlink(path, *args, **kwargs)

    def record_rmdir(path):
        if rolling_back and path == mount_root:
            actions.append(("rmdir", path))
        return rmdir(path)

    def record_rmtree(path, *args, **kwargs):
        if rolling_back and path == root:
            actions.append(("rmtree", path))
        return rmtree(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", record_unlink)
    monkeypatch.setattr(Path, "rmdir", record_rmdir)
    monkeypatch.setattr(linux.shutil, "rmtree", record_rmtree)
    assert _install_with_shares(tmp_path, share_options, runner) == 1
    assert actions == [
        ("systemctl", "disable", "--now", "marathon"),
        ("unlink", helper),
        ("unlink", sudoers),
        ("rmdir", mount_root),
        ("unlink", unit),
        ("unlink", cli),
        ("systemctl", "daemon-reload"),
        ("rmtree", root),
        ("userdel", "marathon"),
    ]
