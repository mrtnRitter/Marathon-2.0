"""Mount and discover SMB shares on Linux."""

# IMPORTS
from contextlib import suppress
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from time import monotonic, sleep

from .share_login import ShareLoginDenied, ShareLoginFailed


# CONFIG
mount_root = Path("/mnt/marathon")
helper_path = Path("/usr/local/libexec/marathon-mount")
_sudo: tuple[str, ...] = ("sudo", "-n")
_smbclient: str = "smbclient"
_mountinfo = Path("/proc/self/mountinfo")
_mountinfo_escape = re.compile(rb"\\(040|011|012|134)")
_log = logging.getLogger(__name__)
_not_configured = "Einhängen nicht eingerichtet"


# EXCEPTIONS
class ShareMountUnavailable(ShareLoginFailed):
    """Report a missing prerequisite for Linux share access."""

    error_number = 50

    def __init__(self, server: str, reason: str):
        super().__init__(server, self.error_number)
        self.args = (f"Einhängen nicht möglich: {reason}",)


# FUNC
def _is_linux() -> bool:
    return sys.platform == "linux"


def _is_mounted(path: Path) -> bool:
    try:
        entries = _mountinfo.read_bytes().split(b"\n")
    except OSError:
        return False
    target = str(path)
    for entry in entries:
        fields = entry.split(b" ", 5)
        if len(fields) < 5:
            continue
        mountpoint = _mountinfo_escape.sub(lambda match: bytes([int(match[1], 8)]), fields[4])
        if os.fsdecode(mountpoint) == target:
            return True
    return False


def _split_username(username: str) -> tuple[str, str]:
    if "\\" in username:
        domain, name = username.split("\\", 1)
        return name, domain
    name, _, domain = username.partition("@")
    return name, domain


def _check_stop(server: str, stop: threading.Event | None) -> None:
    if stop is not None and stop.is_set():
        raise ShareLoginFailed(server, 995)


def _check_wait(server: str, deadline: float, stop: threading.Event | None) -> float:
    _check_stop(server, stop)
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ShareLoginFailed(server, 1460)
    return remaining


def _signal_group(pid: int, sig: signal.Signals) -> None:
    with suppress(OSError):
        os.killpg(pid, sig)


def _close_streams(proc: subprocess.Popen[bytes]) -> None:
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            with suppress(OSError):
                stream.close()


def _abort_group(proc: subprocess.Popen[bytes]) -> None:
    started = monotonic()
    _signal_group(proc.pid, signal.SIGTERM)
    # Allow the helper's cleanup trap to run even if the group leader exits early.
    sleep(max(0, started + 1 - monotonic()))
    _signal_group(proc.pid, signal.SIGKILL)
    try:
        proc.communicate(timeout=max(0, started + 5 - monotonic()))
    except (subprocess.TimeoutExpired, OSError):
        _close_streams(proc)


def _drain_output(
    server: str, proc: subprocess.Popen[bytes], stop: threading.Event | None
) -> bytes | None:
    deadline = monotonic() + 5
    try:
        while True:
            remaining = _check_wait(server, deadline, stop)
            try:
                output, _ = proc.communicate(timeout=min(0.05, remaining))
            except subprocess.TimeoutExpired:
                continue
            return output
    finally:
        _close_streams(proc)


def _run(
    server: str,
    command: list[str],
    timeout_s: float,
    stop: threading.Event | None = None,
    *,
    input_data: bytes | None = None,
    capture: bool = False,
) -> tuple[int, bytes]:
    deadline = monotonic() + timeout_s
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if capture else subprocess.DEVNULL,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise ShareMountUnavailable(server, _not_configured) from None
    except OSError as error:
        raise ShareLoginFailed(server, error.errno or 1) from None

    first_input = {"input": input_data}
    output = None
    needs_drain = False
    try:
        while True:
            # Descendants can keep the output pipe open after the leader exits.
            if proc.poll() is not None:
                needs_drain = True
                break
            remaining = _check_wait(server, deadline, stop)
            try:
                output, _ = proc.communicate(timeout=min(0.05, remaining), **first_input)
            except subprocess.TimeoutExpired:
                first_input = {}
                continue
            break
    except BaseException:
        _abort_group(proc)
        raise
    _signal_group(proc.pid, signal.SIGKILL)
    if needs_drain:
        output = _drain_output(server, proc, stop)
    _check_stop(server, stop)
    return proc.returncode, output or b""


def local_share_path(server: str, share: str) -> Path:
    """Return the local mount path, preserving the spelling of server and share."""
    return mount_root / server / share


def ensure_mount(
    server: str,
    share: str,
    username: str,
    password: str,
    timeout_s: float = 30,
    stop: threading.Event | None = None,
) -> Path:
    """Return the local path, mounting the share if needed."""
    _check_stop(server, stop)
    if not _is_linux():
        raise ShareMountUnavailable(server, "nur unter Linux")
    path = local_share_path(server, share)
    if _is_mounted(path):
        return path
    if not helper_path.is_file():
        raise ShareMountUnavailable(server, _not_configured)
    try:
        input_data = f"{username}\n{password}\n".encode("utf-8")
    except UnicodeError:
        raise ShareLoginFailed(server, 87) from None
    code, _ = _run(server, [*_sudo, str(helper_path), "mount", server, share], timeout_s, stop, input_data=input_data)
    if code == 0:
        return path
    if code == 1:
        raise ShareMountUnavailable(server, _not_configured)
    if code == 3:
        raise ShareMountUnavailable(server, "cifs-utils fehlt")
    if code == 4:
        raise ShareLoginDenied(server)
    raise ShareLoginFailed(server, {2: 87, 5: 53, 6: 1460}.get(code, code))


def release_mounts(server: str, timeout_s: float = 30) -> None:
    """Release the server's mounts, logging failures without raising them."""
    if not _is_linux():
        return
    try:
        code, _ = _run(server, [*_sudo, str(helper_path), "umount", server], timeout_s)
    except ShareMountUnavailable:
        code = 1
    except ShareLoginFailed as error:
        code = error.error_number
    except Exception:
        code = 1
    if code:
        _log.warning("Aushängen von %s fehlgeschlagen: %s", server, code)


def list_shares(
    server: str,
    username: str,
    password: str,
    timeout_s: float = 10,
    stop: threading.Event | None = None,
) -> list[str]:
    """Return non-hidden disk shares in case-insensitive order."""
    _check_stop(server, stop)
    if not _is_linux():
        raise ShareMountUnavailable(server, "nur unter Linux")
    if shutil.which(_smbclient) is None:
        raise ShareMountUnavailable(server, "smbclient fehlt")
    name, domain = _split_username(username)
    contents = f"username = {name}\npassword = {password}\n"
    if domain:
        contents += f"domain = {domain}\n"
    try:
        credentials = contents.encode("utf-8")
    except UnicodeError:
        raise ShareLoginFailed(server, 87) from None
    fd, auth_file = tempfile.mkstemp()
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(credentials)
        code, output = _run(server, [_smbclient, "-L", f"//{server}", "-g", "-A", auth_file], timeout_s, stop, capture=True)
    finally:
        Path(auth_file).unlink(missing_ok=True)
    if b"NT_STATUS_LOGON_FAILURE" in output or b"NT_STATUS_ACCESS_DENIED" in output:
        raise ShareLoginDenied(server)
    if code != 0:
        raise ShareLoginFailed(server, 53)
    shares = []
    for line in output.decode("utf-8", errors="replace").splitlines():
        fields = line.split("|", 2)
        if len(fields) == 3 and fields[0] == "Disk" and not fields[1].endswith("$"):
            shares.append(fields[1])
    return sorted(shares, key=str.casefold)
