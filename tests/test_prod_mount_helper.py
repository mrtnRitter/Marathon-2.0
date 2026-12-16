"""Exercise the generated helper with local substitutes for mount commands."""

# IMPORTS
import getpass
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from marathon.prod.mount_helper import helper_text, sudoers_text


# CONFIG
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX shell required")
password = r"  test-only,p\ass $!  "


# FUNC
@pytest.fixture
def helper(tmp_path: Path):
    stub = tmp_path / "stub"
    stub.mkdir()
    mount_root = tmp_path / "mount root"
    script = tmp_path / "marathon-mount"
    script.write_text(helper_text(str(mount_root), owner=getpass.getuser(), path_value=f"{stub}:/usr/bin:/bin", timeout_s=1))
    stub_code = tmp_path / "stub.py"
    stub_code.write_text('''
import hashlib
import json
import os
import sys
import time
from pathlib import Path

root = Path(__file__).parent
command, *args = sys.argv[1:]
with (root / (command + ".jsonl")).open("a") as log:
    print(json.dumps(args), file=log)
if command in ("mountpoint", "umount") and (root / (command + "-delay")).exists():
    time.sleep(30)
if command == "mountpoint":
    if (root / "force-mounted").exists():
        raise SystemExit(0)
    raise SystemExit(not (Path(args[-1]) / ".mounted").exists())
if command == "umount":
    (Path(args[-1]) / ".mounted").unlink()
if command == "mount":
    secret = os.environ.get("PASSWD")
    received = secret is not None and hashlib.sha256(secret.encode()).hexdigest() == DIGEST
    (root / "password-env.json").write_text(json.dumps(received))
    if (root / "ignore-term").exists():
        os.execl("/bin/sh", "sh", "-c", "trap '' TERM; exec sleep 30")
    if (root / "delay").exists():
        time.sleep(5)
    if (root / "error").exists():
        print((root / "error").read_text(), file=sys.stderr)
        print(secret, file=sys.stderr)
        print(secret)
        raise SystemExit(1)
'''.replace("DIGEST", repr(hashlib.sha256(password.encode()).hexdigest())), encoding="utf-8")
    for name in ("mount", "mountpoint", "mount.cifs", "umount", "chown"):
        program = stub / name
        command = shlex.join((sys.executable, str(stub_code), name))
        program.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
        program.chmod(0o755)
    return script, stub, mount_root


def _run(
    helper, *args: str, username: str = "name", secret: str = password, expected: int = 0,
    message: str = "", within_s: int = 4,
) -> None:
    script = helper[0]
    started = time.monotonic()
    with subprocess.Popen(
        ["/bin/sh", str(script), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, encoding="utf-8", start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(f"{username}\n{secret}\n", timeout=within_s)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            raise
    assert time.monotonic() - started < within_s
    _assert_result(helper, process.returncode, stdout, stderr, expected, message)


def _assert_result(helper, code: int, stdout: str, stderr: str, expected: int, message: str) -> None:
    _, stub, _ = helper
    assert code == expected
    assert stdout == ""
    assert stderr == (f"marathon-mount: {message}\n" if message else "")
    for argv_log in stub.parent.glob("*.jsonl"):
        for line in argv_log.read_text().splitlines():
            assert all(password not in arg for arg in json.loads(line))
    for path in stub.parent.rglob("*"):
        if not path.is_symlink() and path.is_file():
            assert password.encode() not in path.read_bytes()


@pytest.mark.parametrize(("username", "domain"), [("name", None), (r"DOM\name", "DOM"), ("name@dom", "dom")])
def test_mount_success(helper, username: str, domain: str | None) -> None:
    _, stub, mount_root = helper
    _run(helper, "mount", "server", "share name", username=username)
    args = json.loads((stub.parent / "mount.jsonl").read_text())
    assert args[:-1] == ["-t", "cifs", "//server/share name", str(mount_root / "server/share name"), "-o"]
    owner = getpass.getuser()
    identity = "username=name" if domain is None else f"username=name,domain={domain}"
    assert args[-1] == f"{identity},uid={owner},gid={owner},file_mode=0660,dir_mode=0770,nosuid,nodev,noexec"
    assert json.loads((stub.parent / "password-env.json").read_text()) is True
    for directory in (mount_root, mount_root / "server", mount_root / "server/share name"):
        assert directory.stat().st_mode & 0o777 == 0o755


def test_already_mounted(helper) -> None:
    _, stub, mount_root = helper
    target = mount_root / "server/share"
    target.mkdir(parents=True)
    (target / ".mounted").touch()
    _run(helper, "mount", "server", "share")
    assert not (stub.parent / "mount.jsonl").exists()


@pytest.mark.parametrize(("args", "username"), [
    (("mount", "a/b", "share"), "name"),
    (("mount", "server\ninvalid", "share"), "name"),
    (("mount", "server", ".."), "name"),
    (("mount", "server", r"a\b"), "name"),
    (("mount", "server", "a\nb"), "name"),
    (("mount", "server", "é" * 121), "name"),
    (("mount", "server", "share"), ""),
    (("mount", "server", "share"), "na,me"),
    (("mount", "server", "share"), "name@do,m"),
    (("mount", "server", "share"), "é" * 513),
    (("mount", "server"), "name"),
    (("umount", "server", "extra"), "name"),
    (("umount", ".."), "name"),
])
def test_invalid_input(helper, args: tuple[str, ...], username: str) -> None:
    _, stub, mount_root = helper
    _run(helper, *args, username=username, expected=2, message="ungültige Eingabe")
    assert not list(stub.parent.glob("*.jsonl"))
    assert not mount_root.exists()


def test_password_byte_limit(helper) -> None:
    _run(helper, "mount", "server", "share", secret="é" * 513, expected=2, message="ungültige Eingabe")
    assert not list(helper[1].parent.glob("*.jsonl"))
    assert not helper[2].exists()


def test_missing_mount_cifs(helper) -> None:
    _, stub, _ = helper
    # Exclude any host-installed mount.cifs without losing the validator.
    script = helper[0]
    script.write_text(helper_text(str(helper[2]), path_value=str(stub)))
    (stub / "mount.cifs").unlink()
    for command in ("grep", "timeout"):
        (stub / command).symlink_to(shutil.which(command, path="/usr/bin:/bin"))
    _run(helper, "mount", "server", "share", expected=3, message="cifs-utils fehlt")
    assert not (stub.parent / "mount.jsonl").exists()


@pytest.mark.parametrize(("error", "code", "message"), [
    ("mount error(13)", 4, "Anmeldung abgelehnt"),
    *((f"mount error({number})", 5, "Server oder Freigabe nicht erreichbar") for number in (2, 6, 112, 113, 115)),
    ("other mount error", 7, "Einhängen fehlgeschlagen"),
])
def test_mount_error(helper, error: str, code: int, message: str) -> None:
    (helper[1].parent / "error").write_text(error)
    _run(helper, "mount", "server", "share", expected=code, message=message)


def test_mount_timeout(helper) -> None:
    (helper[1].parent / "delay").touch()
    _run(helper, "mount", "server", "share", expected=6, message="Zeitlimit")


def test_mount_ignoring_term_times_out(helper) -> None:
    (helper[1].parent / "ignore-term").touch()
    _run(helper, "mount", "server", "share", expected=6, message="Zeitlimit", within_s=10)


def test_mountpoint_timeout_during_mount(helper) -> None:
    (helper[1].parent / "mountpoint-delay").touch()
    _run(helper, "mount", "server", "share", expected=6, message="Zeitlimit", within_s=10)
    assert not (helper[1].parent / "mount.jsonl").exists()


@pytest.mark.parametrize("command", ["mountpoint", "umount"])
def test_umount_skips_timed_out_target(helper, command: str) -> None:
    _, stub, mount_root = helper
    target = mount_root / "server/share"
    target.mkdir(parents=True)
    (stub.parent / "force-mounted").touch()
    (stub.parent / f"{command}-delay").touch()
    _run(helper, "umount", "server", within_s=20)
    assert target.is_dir()
    assert (stub.parent / "umount.jsonl").exists() == (command == "umount")


@pytest.mark.parametrize(("operation", "blocker"), [("mount", "mkdir"), ("umount", "rmdir")])
def test_outer_timeout_bounds_directory_operation(helper, operation: str, blocker: str) -> None:
    script, stub, mount_root = helper
    script.write_text(helper_text(str(mount_root), path_value=f"{stub}:/usr/bin:/bin", outer_timeout_s=2))
    sleeper = stub / blocker
    marker = shlex.quote(str(stub.parent / "directory-operation"))
    sleeper.write_text(f"#!/bin/sh\nprintf '%s' {blocker} >{marker}\nexec sleep 60\n")
    sleeper.chmod(0o755)

    args = ("server", "share") if operation == "mount" else ("server",)
    if operation == "umount":
        (mount_root / "server/share").mkdir(parents=True)
    _run(helper, operation, *args, expected=6, message="Zeitlimit", within_s=10)
    assert (stub.parent / "directory-operation").read_text() == blocker


def test_outer_timeout_reports_killed_process(helper) -> None:
    timeout = helper[1] / "timeout"
    timeout.write_text("#!/bin/sh\nexit 137\n")
    timeout.chmod(0o755)
    _run(helper, "umount", "server", expected=6, message="Zeitlimit")


def test_umount_cleans_up_mountpoints(helper) -> None:
    _, stub, mount_root = helper
    server = mount_root / "server"
    targets = [server / "share a", server / ".share b"]
    for target in targets:
        target.mkdir(parents=True)
        (target / ".mounted").touch()
    _run(helper, "umount", "server")
    calls = (stub.parent / "umount.jsonl").read_text().splitlines()
    assert sorted(map(json.loads, calls)) == sorted(["-l", str(target)] for target in targets)
    assert not server.exists()


def test_umount_unknown_address(helper) -> None:
    _run(helper, "umount", "unknown")
    assert not (helper[1].parent / "umount.jsonl").exists()


def test_shell_syntax(helper) -> None:
    subprocess.run(["/bin/sh", "-n", str(helper[0])], check=True, timeout=4)


def test_sudoers_text() -> None:
    assert sudoers_text() == "marathon ALL=(root) NOPASSWD: /usr/local/libexec/marathon-mount\n"


def test_existing_directories_are_root_owned(helper) -> None:
    _, stub, mount_root = helper
    target = mount_root / "server/share"
    target.mkdir(parents=True)
    _run(helper, "mount", "server", "share")
    args = json.loads((stub.parent / "chown.jsonl").read_text())
    assert args == ["root:root", str(mount_root), str(target.parent), str(target)]
