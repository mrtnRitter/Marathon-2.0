"""Exercise the Linux share commands with local shell scripts."""

# IMPORTS
import os
import signal
from pathlib import Path
import subprocess
import threading
from time import monotonic, sleep

import pytest

from marathon.common import share_mount
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed


# CONFIG
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX shell scripts required")


# FUNC
@pytest.fixture
def _commands(tmp_path, monkeypatch):
    monkeypatch.setattr(share_mount, "_sudo", ())
    monkeypatch.setattr(share_mount, "_is_linux", lambda: True)
    mountinfo = tmp_path / "mountinfo"
    mountinfo.touch()
    monkeypatch.setattr(share_mount, "_mountinfo", mountinfo)
    monkeypatch.setattr(share_mount, "mount_root", tmp_path)
    monkeypatch.setattr(share_mount, "helper_path", tmp_path / "helper")
    monkeypatch.setattr(share_mount, "_smbclient", str(tmp_path / "smbclient"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _script(name, body):
    path = Path(name)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o700)


def _mount(**kwargs):
    return share_mount.ensure_mount("Server", "Media", "user", "pass", **kwargs)


def _list(username="user", **kwargs):
    return share_mount.list_shares("Server", username, "pass", **kwargs)


def _assert_child_exited(start):
    child_pid = int(Path("child_pid").read_text())
    child_stat = Path(f"/proc/{child_pid}/stat")
    deadline = min(start + 3, monotonic() + 1)
    while monotonic() < deadline:
        try:
            state = child_stat.read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            break
        # PID 1 may not yet have reaped the terminated child.
        if state == "Z":
            break
        sleep(0.01)
    else:
        try:
            os.kill(child_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        pytest.fail("Child process survived mount completion or cancellation")


def test_mount_passes_credentials_only_on_stdin(_commands):
    _script("helper", 'cat > stdin; printf "%s\\n" "$@" > argv')
    assert _mount() == share_mount.local_share_path("Server", "Media") == _commands / "Server" / "Media"
    assert Path("stdin").read_bytes() == b"user\npass\n"
    assert Path("argv").read_bytes() == b"mount\nServer\nMedia\n"


def test_already_mounted_skips_helper(_commands):
    _script("helper", "touch called")
    mountinfo = _commands / "mountinfo"
    mountinfo.write_text(f"31 20 0:40 / {_commands}/srv/My\\040Share rw - cifs //srv/MyShare rw\n")
    expected = _commands / "srv" / "My Share"
    assert share_mount.ensure_mount("srv", "My Share", "user", "pass") == expected
    assert not Path("called").exists()


@pytest.mark.parametrize("exit_code, error_number", [(2, 87), (5, 53), (6, 1460), (7, 7)])
def test_mount_error_number(_commands, exit_code, error_number):
    _script("helper", f"exit {exit_code}")
    with pytest.raises(ShareLoginFailed) as error:
        _mount()
    assert error.value.error_number == error_number


def test_mount_denied(_commands):
    _script("helper", "exit 4")
    with pytest.raises(ShareLoginDenied):
        _mount()


@pytest.mark.parametrize("exit_code, reason", [
    (1, "Einhängen nicht eingerichtet"), (3, "cifs-utils fehlt"), (None, "Einhängen nicht eingerichtet"),
])
def test_mount_unavailable(_commands, exit_code, reason):
    if exit_code is not None:
        _script("helper", f"exit {exit_code}")
    with pytest.raises(share_mount.ShareMountUnavailable) as error:
        _mount()
    assert error.value.error_number == 50
    assert str(error.value) == f"Einhängen nicht möglich: {reason}"


def test_missing_sudo(_commands, monkeypatch):
    _script("helper", "exit 0")
    monkeypatch.setattr(share_mount, "_sudo", (str(_commands / "missing-sudo"), "-n"))
    with pytest.raises(share_mount.ShareMountUnavailable, match="Einhängen nicht eingerichtet"):
        _mount()


@pytest.mark.parametrize("name, call", [("helper", _mount), ("smbclient", _list)])
def test_stopped_before_call_skips_platform_and_command(_commands, monkeypatch, name, call):
    _script(name, "touch called")
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(share_mount, "_is_linux", lambda: pytest.fail("Platform check after stop"))
    with pytest.raises(ShareLoginFailed) as error:
        call(stop=stop)
    assert error.value.error_number == 995
    assert not Path("called").exists()


@pytest.mark.parametrize("name, call, stopped", [
    ("helper", _mount, False), ("helper", _mount, True), ("smbclient", _list, False), ("smbclient", _list, True),
])
def test_hung_process_is_killed(_commands, caplog, name, call, stopped):
    _script(name, 'echo "$$" > pid; printf "%s\\n" "$5" > auth_path; exec sleep 30')
    stop = threading.Event()
    timer = threading.Timer(0.2, stop.set)
    if stopped:
        timer.start()
    start = monotonic()
    try:
        with pytest.raises(ShareLoginFailed) as error:
            call(timeout_s=10 if stopped else 0.3, stop=stop)
        assert 1 <= monotonic() - start < 3
        assert error.value.error_number == (995 if stopped else 1460)
        assert "pass" not in str(error.value)
        assert "pass" not in caplog.text
        with pytest.raises(ProcessLookupError):
            os.kill(int(Path("pid").read_text()), 0)
        if name == "smbclient":
            assert not Path(Path("auth_path").read_text().strip()).exists()
    finally:
        timer.cancel()
        if stopped:
            timer.join(timeout=1)


@pytest.mark.parametrize("username, contents", [
    ("DOM\\u", "username = u\npassword = pass\ndomain = DOM\n"),
    ("u@dom", "username = u\npassword = pass\ndomain = dom\n"),
    ("u", "username = u\npassword = pass\n"),
])
def test_list_shares_filters_and_cleans_credentials(_commands, username, contents):
    _script("smbclient", '''printf '%s\\n' "$@" > argv
stat -c '%a' "$5" > mode
cat "$5" > credentials
printf '%s\\n' 'Disk|media|x' 'Disk|ADMIN$|' 'IPC|IPC$|' 'Disk|Archiv|' ''')
    assert _list(username) == ["Archiv", "media"]
    *args, auth_path = Path("argv").read_text().splitlines()
    assert args == ["-L", "//Server", "-g", "-A"]
    assert Path("mode").read_text().strip() == "600"
    assert Path("credentials").read_text() == contents
    assert not Path(auth_path).exists()


@pytest.mark.parametrize("status", ["NT_STATUS_LOGON_FAILURE", "NT_STATUS_ACCESS_DENIED"])
def test_list_shares_denied_and_cleans_credentials(_commands, status):
    _script("smbclient", f'printf "%s\\n" "$5" > auth_path; echo {status} >&2; exit 1')
    with pytest.raises(ShareLoginDenied):
        _list()
    assert not Path(Path("auth_path").read_text().strip()).exists()


def test_list_shares_other_error(_commands):
    _script("smbclient", "exit 1")
    with pytest.raises(ShareLoginFailed) as error:
        _list()
    assert error.value.error_number == 53


def test_smbclient_missing(_commands):
    with pytest.raises(share_mount.ShareMountUnavailable, match="smbclient fehlt"):
        _list()


def test_linux_only(_commands, monkeypatch):
    monkeypatch.setattr(share_mount, "_is_linux", lambda: False)
    _script("helper", "touch called")
    for call in (_mount, _list):
        with pytest.raises(share_mount.ShareMountUnavailable, match="nur unter Linux"):
            call()
    share_mount.release_mounts("Server")
    assert not Path("called").exists()


def test_release_mounts_warns_without_raising(_commands, caplog):
    _script("helper", 'printf "%s\\n" "$@" > argv; exit 7')
    share_mount.release_mounts("Server")
    assert Path("argv").read_text() == "umount\nServer\n"
    assert "Aushängen von Server fehlgeschlagen: 7" in caplog.messages


def test_release_mounts_times_out(_commands, caplog):
    _script("helper", 'echo "$$" > pid; exec sleep 30')
    start = monotonic()
    share_mount.release_mounts("Server", timeout_s=0.3)
    assert monotonic() - start < 2
    assert "Aushängen von Server fehlgeschlagen: 1460" in caplog.messages
    with pytest.raises(ProcessLookupError):
        os.kill(int(Path("pid").read_text()), 0)


def test_stop_on_process_exit_is_reported(_commands, monkeypatch):
    _script("helper", 'read -r username; exit 0')
    stop = threading.Event()

    class _StoppedPopen(subprocess.Popen):
        def communicate(self, *args, **kwargs):
            output = super().communicate(*args, **kwargs)
            assert self.returncode == 0
            stop.set()
            return output

    monkeypatch.setattr(share_mount.subprocess, "Popen", _StoppedPopen)
    with pytest.raises(ShareLoginFailed) as error:
        _mount(stop=stop)
    assert error.value.error_number == 995


def test_exit_already_known_at_deadline_check_is_timely(_commands, monkeypatch):
    _script("helper", 'read -r username; exit 0')
    now = 0.0

    class _LateObservationPopen(subprocess.Popen):
        def communicate(self, *, timeout, **kwargs):
            nonlocal now
            if now == 0:
                now = 0.99
                super().communicate(timeout=1, **kwargs)
                assert self.returncode == 0
                now = 1.01
                raise subprocess.TimeoutExpired(self.args, timeout)
            return None, None

    monkeypatch.setattr(share_mount, "monotonic", lambda: now)
    monkeypatch.setattr(share_mount.subprocess, "Popen", _LateObservationPopen)
    assert _mount(timeout_s=1) == share_mount.local_share_path("Server", "Media")


def test_timeout_allows_helper_term_trap(_commands):
    _script("helper", "trap 'touch marker; exit 1' TERM\nsleep 30")
    start = monotonic()
    with pytest.raises(ShareLoginFailed) as error:
        _mount(timeout_s=0.3)
    assert error.value.error_number == 1460
    assert monotonic() - start < 3
    assert Path("marker").exists()


@pytest.mark.skipif(not Path("/proc/self/stat").is_file(), reason="Linux procfs required")
@pytest.mark.parametrize("outcome", ["success", "timeout", "stop"])
def test_mount_cleans_up_term_ignoring_child(_commands, outcome):
    helper_end = "exit 0" if outcome == "success" else "wait"
    _script("helper", f'''trap 'exit 1' TERM
(trap '' TERM; exec sleep 30) &
echo "$!" > child_pid
{helper_end}''')
    stop = threading.Event()
    timer = threading.Timer(0.2, stop.set)
    start = monotonic()
    if outcome == "stop":
        timer.start()
    try:
        if outcome == "success":
            assert _mount(timeout_s=1) == share_mount.local_share_path("Server", "Media")
            assert monotonic() - start < 1
        else:
            with pytest.raises(ShareLoginFailed) as error:
                _mount(timeout_s=0.3 if outcome == "timeout" else 2, stop=stop)
            assert error.value.error_number == (1460 if outcome == "timeout" else 995)
    finally:
        timer.cancel()
        if outcome == "stop":
            timer.join(timeout=1)
    _assert_child_exited(start)


@pytest.mark.skipif(not Path("/proc/self/stat").is_file(), reason="Linux procfs required")
@pytest.mark.parametrize("name, call", [("helper", _mount), ("smbclient", _list)])
def test_exited_command_kills_child_holding_output_pipe(_commands, monkeypatch, name, call):
    if name == "helper":
        class _CapturedPopen(subprocess.Popen):
            def __init__(self, *args, **kwargs):
                # Mount commands normally discard output; force pipes to exercise this path.
                kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(share_mount.subprocess, "Popen", _CapturedPopen)
    _script(name, '''sleep 30 &
echo "$!" > child_pid
printf '%s\\n' 'Disk|a|'
exit 0''')
    expected = share_mount.local_share_path("Server", "Media") if name == "helper" else ["a"]
    start = monotonic()
    try:
        assert call(timeout_s=1) == expected
        assert monotonic() - start < 3
    finally:
        _assert_child_exited(start)


@pytest.mark.skipif(not Path("/proc/self/stat").is_file(), reason="Linux procfs required")
def test_stop_during_output_drain_is_prompt(_commands, monkeypatch):
    _script("helper", '''sleep 30 &
echo "$!" > child_pid
exit 0''')
    stop = threading.Event()
    timer = threading.Timer(0.1, stop.set)
    pending_signals = []
    commands = []

    class _CapturedPopen(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            super().__init__(*args, **kwargs)
            commands.append(self)

        def communicate(self, *args, **kwargs):
            if pending_signals and timer.ident is None:
                timer.start()
            return super().communicate(*args, **kwargs)

    def defer_signal(pid, sig):
        # Keep the pipe open to model a child the parent cannot signal.
        pending_signals.append((pid, sig))

    monkeypatch.setattr(share_mount, "_signal_group", defer_signal)
    monkeypatch.setattr(share_mount.subprocess, "Popen", _CapturedPopen)
    start = monotonic()
    try:
        with pytest.raises(ShareLoginFailed) as error:
            _mount(timeout_s=1, stop=stop)
        assert error.value.error_number == 995
        assert monotonic() - start < 1
        assert pending_signals == [(commands[0].pid, signal.SIGKILL)]
        assert commands[0].stdin.closed and commands[0].stdout.closed
    finally:
        timer.cancel()
        if timer.ident is not None:
            timer.join(timeout=1)
        for proc in commands:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=1)
        if Path("child_pid").exists():
            _assert_child_exited(monotonic())


def test_abort_bounds_reaping_and_closes_streams(_commands, monkeypatch):
    _script("helper", "exit 0")
    now = 0.0
    signals = []
    closed = []

    def advance(seconds):
        nonlocal now
        now += seconds

    def killpg(pid, sig):
        assert pid == 42
        signals.append((sig, now))
        if sig == signal.SIGTERM:
            raise ProcessLookupError
        raise PermissionError

    class _Stream:
        def __init__(self, name):
            self.name = name

        def close(self):
            closed.append(self.name)
            if self.name == "stdin":
                raise OSError

    class _UnreapablePopen:
        pid = 42
        stdin, stdout, stderr = _Stream("stdin"), _Stream("stdout"), None

        def __init__(self, *args, **kwargs):
            pass

        def poll(self):
            return None

        def communicate(self, *, timeout, input=None):
            assert timeout == (0.05 if not signals else 4)
            advance(timeout)
            raise subprocess.TimeoutExpired("helper", timeout)

    monkeypatch.setattr(share_mount, "monotonic", lambda: now)
    monkeypatch.setattr(share_mount, "sleep", advance, raising=False)
    monkeypatch.setattr(share_mount.os, "killpg", killpg)
    monkeypatch.setattr(share_mount.subprocess, "Popen", _UnreapablePopen)
    with pytest.raises(ShareLoginFailed) as error:
        _mount(timeout_s=0.05)
    assert error.value.error_number == 1460
    assert signals == [(signal.SIGTERM, 0.05), (signal.SIGKILL, 1.05)]
    assert closed == ["stdin", "stdout"]
    assert now == 5.05


def test_stop_during_missing_helper_check_keeps_unavailable(_commands, monkeypatch):
    stop = threading.Event()

    class _MissingHelper:
        def is_file(self):
            stop.set()
            return False

    monkeypatch.setattr(share_mount, "helper_path", _MissingHelper())
    with pytest.raises(share_mount.ShareMountUnavailable, match="Einhängen nicht eingerichtet"):
        _mount(stop=stop)
    assert stop.is_set()
