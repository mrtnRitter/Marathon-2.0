"""Linux production installation support."""

# IMPORTS
import os
import shlex
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Callable

from marathon.server.config import load_server_config


Runner = Callable[[list[str], float, Path | None], int]


# CONFIG
install_root = Path("/opt/marathon")
service_user = "marathon"
service_name = "marathon"
unit_file = Path("/etc/systemd/system/marathon.service")
cli_file = Path("/usr/local/bin/marathon")
payload_marker = "__MARATHON_PAYLOAD__"
already_installed_text = "Marathon ist bereits installiert unter {root}. Updates über Einstellungen → Update."


# STATIC
_unit_template = """[Unit]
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
_help_text = """Befehle (mit sudo):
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
def unit_text(root: Path = install_root) -> str:
    """Return the systemd unit with paths rooted at the installation directory."""
    return _unit_template.format(root=root)


def cli_text(root: Path = install_root) -> str:
    """Return the POSIX command-line wrapper for Marathon administration."""
    quoted_root = shlex.quote(str(root))
    python = shlex.quote(str(root / ".tools/python/bin/python3"))
    run_file = shlex.quote(str(root / "run.py"))
    return f'''#!/bin/sh
set -eu

command=${{1:-help}}
if [ "$#" -gt 0 ]; then
    shift
fi

if [ "$command" = "help" ]; then
    cat <<'MARATHON_HELP'
{_help_text}MARATHON_HELP
    exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
    printf 'Bitte mit sudo ausführen: sudo marathon %s\\n' "$command"
    exit 1
fi

cd {quoted_root}
case "$command" in
    status)
        exec systemctl status marathon
        ;;
    start|stop)
        exec systemctl "$command" marathon
        ;;
    restart)
        exec systemctl reload marathon
        ;;
    logs)
        exec journalctl -u marathon -f
        ;;
    admin-code|test-dummy-code|root-ca)
        exec runuser -u marathon -- {python} {run_file} "$command"
        ;;
    mail-test)
        exec runuser -u marathon -- {python} {run_file} mail-test "$@"
        ;;
    *)
        printf 'Unbekannter Befehl: %s – „marathon help“ zeigt alle Befehle\\n' "$command"
        exit 2
        ;;
esac
'''


def installer_header(
    root: Path = install_root,
    systemd_dir: Path = Path("/run/systemd/system"),
) -> str:
    """Return the self-extracting POSIX shell header for a Linux installer."""
    quoted_root = shlex.quote(str(root))
    quoted_systemd = shlex.quote(str(systemd_dir))
    parent = shlex.quote(str(root.parent))
    existing_message = shlex.quote(already_installed_text.format(root=root))
    return f'''#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    printf 'Bitte mit sudo ausführen: sudo sh %s\\n' "${{0##*/}}"
    exit 1
fi
if [ "$(uname -m)" != "x86_64" ]; then
    printf 'Nur für x86_64-Linux\\n'
    exit 1
fi
if [ ! -d {quoted_systemd} ]; then
    printf 'systemd fehlt – Marathon braucht systemd\\n'
    exit 1
fi
if [ -e {quoted_root} ] || [ -L {quoted_root} ]; then
    printf '%s\\n' {existing_message}
    exit 1
fi

mkdir -p {parent}
tmp=$(mktemp -d {shlex.quote(str(root.parent / 'marathon-setup.XXXXXX'))})
cleanup() {{
    if [ -e "$tmp" ]; then
        rm -rf -- "$tmp"
    fi
}}
trap cleanup 0
trap 'cleanup; exit 1' HUP INT TERM
payload_line=$(awk '/^__MARATHON_PAYLOAD__$/ {{ print NR + 1; exit }}' "$0")
tail -n +"$payload_line" "$0" | tar -xzf - -C "$tmp" --no-same-owner
mkdir -p "$tmp/.tools"
tar -xzf "$tmp/.build/python.tar.gz" -C "$tmp/.tools" --no-same-owner
cd "$tmp"
"$tmp/.tools/python/bin/python3" -m marathon.prod.setup --source "$tmp" --root {quoted_root} || exit $?
exit 0
{payload_marker}
'''


def _default_runner(command: list[str], timeout: float, cwd: Path | None) -> int:
    """Run one local command with a bounded wait and no interactive input."""
    return subprocess.run(
        command,
        cwd=cwd,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        check=False,
    ).returncode


def _default_http_get(url: str, timeout: float) -> int:
    """Fetch one health-check response with a timeout."""
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status


def _command_text(command: list[str]) -> str:
    """Format a command for actionable installation errors."""
    return shlex.join(command)


def _run_command(
    command: list[str],
    timeout: float,
    cwd: Path | None,
    runner: Runner,
) -> int:
    """Run a bounded command and format execution errors consistently."""
    try:
        return runner(command, timeout, cwd)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{_command_text(command)} (Zeitlimit {timeout:g} s)") from error
    except Exception as error:
        raise RuntimeError(f"{_command_text(command)} ({error})") from error


def _run_checked(command: list[str], timeout: float, cwd: Path | None, runner: Runner) -> None:
    """Require a successful exit from one bounded command."""
    result = _run_command(command, timeout, cwd, runner)
    if result != 0:
        raise RuntimeError(f"{_command_text(command)} (Exit-Code {result})")


def _rollback(
    root: Path,
    unit_path: Path,
    cli_path: Path,
    root_created: bool,
    user_created: bool,
    unit_written: bool,
    cli_written: bool,
    enable_attempted: bool,
    runner: Runner,
) -> list[str]:
    """Attempt every applicable reverse step and collect failures."""
    errors = []

    if enable_attempted:
        try:
            _run_checked(["systemctl", "disable", "--now", service_name], 120, None, runner)
        except BaseException as error:
            errors.append(str(error) or type(error).__name__)

    for path, was_written in ((cli_path, cli_written), (unit_path, unit_written)):
        if not was_written:
            continue
        try:
            path.unlink(missing_ok=True)
        except BaseException as error:
            detail = str(error) or type(error).__name__
            errors.append(f"unlink {path} ({detail})")

    if unit_written:
        try:
            _run_checked(["systemctl", "daemon-reload"], 120, None, runner)
        except BaseException as error:
            errors.append(str(error) or type(error).__name__)

    if root_created:
        try:
            shutil.rmtree(root)
        except FileNotFoundError:
            pass
        except BaseException as error:
            detail = str(error) or type(error).__name__
            errors.append(f"rmtree {root} ({detail})")

    if user_created:
        try:
            _run_checked(["userdel", service_user], 120, None, runner)
        except BaseException as error:
            errors.append(str(error) or type(error).__name__)
    return errors


def _health_url(config_file: Path) -> tuple[str, str]:
    """Read the configured host, port, and public URL for the health check."""
    config = load_server_config(config_file)
    server = getattr(config, "server", config)
    host = server.host
    if host in ("", "0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"http://{host}:{server.port}/api/v1/health", config.proxy.public_url


def install(
    source_dir: Path,
    *,
    root: Path = install_root,
    unit_path: Path = unit_file,
    cli_path: Path = cli_file,
    runner: Runner | None = None,
    http_get: Callable[[str, float], int] | None = None,
    health_timeout_s: float = 120.0,
    health_poll_s: float = 2.0,
) -> int:
    """Install Marathon on Linux, rolling back failures before service start."""
    command_runner = runner or _default_runner
    get = http_get or _default_http_get
    user_created = False
    root_created = False
    unit_written = False
    cli_written = False
    enable_attempted = False

    try:
        user_exists = _run_command(["id", "-u", service_user], 120, None, command_runner) == 0
        if not user_exists:
            _run_checked(
                [
                    "useradd", "--system", "--home-dir", str(root), "--no-create-home",
                    "--shell", "/usr/sbin/nologin", service_user,
                ],
                120,
                None,
                command_runner,
            )
            user_created = True

        source_was_present = source_dir.exists() or source_dir.is_symlink()
        root_was_present = root.exists() or root.is_symlink()
        try:
            os.rename(source_dir, root)
        except OSError as error:
            raise RuntimeError(f"os.rename {source_dir} {root} ({error})") from error
        finally:
            root_created = (
                source_was_present
                and not root_was_present
                and (root.exists() or root.is_symlink())
                and not (source_dir.exists() or source_dir.is_symlink())
            )

        _run_checked(["chown", "-R", f"{service_user}:{service_user}", str(root)], 120, None, command_runner)
        _run_checked(
            [
                "runuser", "-u", service_user, "--",
                str(root / ".tools/python/bin/python3"), str(root / "build.py"), "--install",
            ],
            1800,
            root,
            command_runner,
        )

        try:
            unit_path.parent.mkdir(parents=True, exist_ok=True)
            with unit_path.open("w", encoding="utf-8", newline="\n") as unit_stream:
                unit_written = True
                unit_stream.write(unit_text(root))
            unit_path.chmod(0o644)
            cli_path.parent.mkdir(parents=True, exist_ok=True)
            with cli_path.open("w", encoding="utf-8", newline="\n") as cli_stream:
                cli_written = True
                cli_stream.write(cli_text(root))
            cli_path.chmod(0o755)
        except OSError as error:
            raise RuntimeError(f"write unit/command files ({error})") from error

        _run_checked(["systemctl", "daemon-reload"], 120, None, command_runner)
        enable_attempted = True
        _run_checked(["systemctl", "enable", "--now", service_name], 120, None, command_runner)
    except BaseException as error:
        failure = "abgebrochen" if isinstance(error, KeyboardInterrupt) else str(error)
        print(f"Installation fehlgeschlagen: {failure}")
        rollback_errors = _rollback(
            root,
            unit_path,
            cli_path,
            root_created,
            user_created,
            unit_written,
            cli_written,
            enable_attempted,
            command_runner,
        )
        for rollback_error in rollback_errors:
            print(f"Rückbau unvollständig: {rollback_error}")
        return 1

    try:
        health_url, public_url = _health_url(root / "config" / "marathon.toml")
    except Exception:
        print("Dienst gestartet, aber noch nicht erreichbar – sudo marathon logs")
        return 0

    get_time = time.monotonic
    deadline = get_time() + health_timeout_s
    while True:
        try:
            if get(health_url, 3.0) == 200:
                print(f"Marathon läuft: {public_url}")
                print("Admin-Code: sudo marathon admin-code")
                return 0
        except Exception:
            pass

        remaining = deadline - get_time()
        if remaining <= 0:
            break
        time.sleep(min(max(0.0, health_poll_s), remaining))

    print("Dienst gestartet, aber noch nicht erreichbar – sudo marathon logs")
    return 0


# MAIN


# EXEC
