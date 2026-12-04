"""Tests for offline production installer bundles."""

import io
import os
import subprocess
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import build
from marathon.prod import bundle
from marathon.prod.linux import installer_header


def test_payload_entries_maps_and_sorts_payload_paths(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    files = ["marathon/server/app.py", "build.py"]
    wheels_dir = tmp_path / "wheels"
    wheels_dir.mkdir()
    wheel = wheels_dir / "service.whl"
    wheel.write_bytes(b"wheel")
    postgres = tmp_path / "postgres.jar"
    caddy = tmp_path / "caddy.zip"
    python_archive = tmp_path / "python.tar.gz"

    entries = bundle.payload_entries(root, files, wheels_dir, [postgres, caddy], python_archive)

    assert [(name, path) for name, path in entries] == [
        (".build/downloads/caddy.zip", caddy),
        (".build/downloads/postgres.jar", postgres),
        (".build/python.tar.gz", python_archive),
        (".build/wheels/service.whl", wheel),
        ("build.py", root / "build.py"),
        ("marathon/server/app.py", root / "marathon/server/app.py"),
    ]


def test_payload_entries_rejects_duplicate_targets(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    wheels = tmp_path / "wheels"
    wheels.mkdir()

    with pytest.raises(ValueError, match="(?i)duplicate|doppelt|mehrfach"):
        bundle.payload_entries(root, [".build/python.tar.gz"], wheels, [], tmp_path / "python.tar.gz")


def test_write_linux_installer_appends_readable_tar_with_safe_metadata(tmp_path: Path) -> None:
    source_a = tmp_path / "alpha.txt"
    source_b = tmp_path / "nested" / "beta.txt"
    source_a.write_bytes(b"alpha")
    source_b.parent.mkdir()
    source_b.write_bytes(b"beta")
    output = tmp_path / "installer.run"
    header = "#!/bin/sh\nheader\n__MARATHON_PAYLOAD__\n"

    bundle.write_linux_installer([("alpha.txt", source_a), ("nested/beta.txt", source_b)], output, header)

    contents = output.read_bytes()
    header_bytes = header.encode("utf-8")
    assert contents.startswith(header_bytes)
    assert contents[len(header_bytes):].startswith(b"\x1f\x8b")
    with tarfile.open(fileobj=io.BytesIO(contents[len(header_bytes):]), mode="r:gz") as archive:
        members = archive.getmembers()
        assert [member.name for member in members] == ["alpha.txt", "nested/beta.txt"]
        assert [archive.extractfile(member).read() for member in members] == [b"alpha", b"beta"]
        for member in members:
            assert member.isfile()
            assert member.mode == 0o644
            assert (member.uid, member.gid, member.uname, member.gname) == (0, 0, "", "")
    assert output.stat().st_mode & 0o777 == 0o755


@pytest.mark.parametrize("unsafe", ["/absolute", "../escape", "nested/../../escape"])
def test_write_linux_installer_rejects_unsafe_paths(tmp_path: Path, unsafe: str) -> None:
    source = tmp_path / "source"
    source.write_text("payload", encoding="utf-8")

    with pytest.raises(ValueError):
        bundle.write_linux_installer([(unsafe, source)], tmp_path / "installer.run", "header\n")


def _write_tool(directory: Path, name: str, contents: str) -> Path:
    path = directory / name
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_linux_installer_runs_header_with_python_from_payload(tmp_path: Path) -> None:
    systemd_dir = tmp_path / "systemd"
    systemd_dir.mkdir()
    install_root = tmp_path / "opt" / "marathon"
    fake_python = tmp_path / "python" / "bin" / "python3"
    fake_python.parent.mkdir(parents=True)
    args_file = tmp_path / "python-args"
    fake_python.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" > "$MARATHON_ARGS"\n', encoding="utf-8"
    )
    fake_python.chmod(0o755)
    python_archive = io.BytesIO()
    with tarfile.open(fileobj=python_archive, mode="w:gz") as archive:
        info = tarfile.TarInfo("python/bin/python3")
        data = fake_python.read_bytes()
        info.size = len(data)
        info.mode = 0o755
        archive.addfile(info, io.BytesIO(data))
    archive_path = tmp_path / "python.tar.gz"
    archive_path.write_bytes(python_archive.getvalue())
    installer = tmp_path / "marathon-prod.run"
    header = installer_header(install_root, systemd_dir)
    bundle.write_linux_installer([(".build/python.tar.gz", archive_path)], installer, header)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_tool(bin_dir, "id", '#!/bin/sh\nprintf "0\\n"\n')
    _write_tool(bin_dir, "uname", '#!/bin/sh\nprintf "x86_64\\n"\n')
    environment = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "MARATHON_ARGS": str(args_file),
    }
    result = subprocess.run(["sh", str(installer)], env=environment, capture_output=True, text=True, timeout=10)

    assert result.returncode == 0, result.stderr
    arguments = args_file.read_text(encoding="utf-8").strip().split()
    assert arguments[:2] == ["-m", "marathon.prod.setup"]
    assert arguments[2] == "--source"
    source_root = Path(arguments[3])
    assert source_root.parent == install_root.parent
    assert arguments[4:] == ["--root", str(install_root)]
    assert not list(install_root.parent.glob("marathon-setup.*"))


def test_write_windows_payload_writes_posix_zip_entries(tmp_path: Path) -> None:
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    output = tmp_path / "payload.zip"

    bundle.write_windows_payload([("config/one.txt", first), (".build/two.txt", second)], output)

    with zipfile.ZipFile(output) as archive:
        assert archive.namelist() == [".build/two.txt", "config/one.txt"]
        assert archive.read("config/one.txt") == b"one"
        assert archive.read(".build/two.txt") == b"two"
        assert all(item.compress_type == zipfile.ZIP_DEFLATED for item in archive.infolist())


def test_pyinstaller_command_is_exact(tmp_path: Path) -> None:
    client_python = tmp_path / "client venv" / "python"
    root = tmp_path / "repo root"
    payload_zip = tmp_path / "payload.zip"
    icon = root / "marathon" / "common" / "marathon.ico"
    work_dir = tmp_path / "work"
    dist_dir = tmp_path / "dist"

    assert bundle.pyinstaller_command(client_python, root, payload_zip, icon, work_dir, dist_dir, "Setup") == [
        str(client_python), "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console",
        "--name", "Setup", "--icon", str(icon), "--add-data", f"{payload_zip}{os.pathsep}.",
        "--paths", str(root), "--hidden-import", "marathon.prod.windows", "--distpath", str(dist_dir),
        "--workpath", str(work_dir), "--specpath", str(work_dir), str(root / "marathon/prod/setup.py"),
    ]


def _installer_build(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, windows: bool):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "build.py").write_text("source", encoding="utf-8")
    icon = root / "marathon" / "common" / "marathon.ico"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"icon")
    build_dir = root / ".build"
    downloads = build_dir / "downloads"
    output_dir = root / ".data" / "packages" / "out"
    installer_dir = build_dir / "installer"
    installer_dir.mkdir(parents=True)
    (installer_dir / "stale").write_text("remove", encoding="utf-8")
    monkeypatch.setattr(build, "root_dir", root)
    monkeypatch.setattr(build, "build_dir", build_dir)
    monkeypatch.setattr(build, "download_dir", downloads)
    monkeypatch.setattr(build, "package_out_dir", output_dir)
    monkeypatch.setattr(build, "is_windows", windows)
    monkeypatch.setattr(build, "release_version", "9.8.7")
    monkeypatch.setattr(build, "_update_package_files", lambda: ["build.py"])
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="dev")))
    calls = []
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "build_ui", lambda: calls.append("build_ui"))
    monkeypatch.setattr(build, "setup_client_venv", lambda: calls.append("setup_client_venv"))
    monkeypatch.setattr(build, "client_venv_python", lambda: root / ".build" / "client-venv" / "python.exe")

    def fake_download_wheels(target_dir: Path, key: tuple[str, str]) -> None:
        calls.append(("download_wheels", key))
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / f"{key[0]}-wheel.whl").write_bytes(key[0].encode())

    monkeypatch.setattr(build, "download_wheels", fake_download_wheels)

    def fetch_archive(kind: str):
        def fetch(key: tuple[str, str]) -> Path:
            calls.append((kind, key))
            downloads.mkdir(parents=True, exist_ok=True)
            path = downloads / f"{kind}-{key[0]}.archive"
            path.write_bytes(f"{kind}:{key}".encode())
            return path
        return fetch

    monkeypatch.setattr(build, "fetch_postgres_archive", fetch_archive("postgres"))
    monkeypatch.setattr(build, "fetch_caddy_archive", fetch_archive("caddy"))
    monkeypatch.setattr(build, "fetch_python_archive", fetch_archive("python"))
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if command[:3] == ["git", "status", "--porcelain"]:
            return SimpleNamespace(stdout="")
        if command[:3] == ["git", "rev-parse", "HEAD"]:
            return SimpleNamespace(stdout="a" * 40)
        if "PyInstaller" in command:
            dist = Path(command[command.index("--distpath") + 1])
            name = command[command.index("--name") + 1]
            dist.mkdir(parents=True, exist_ok=True)
            (dist / f"{name}.exe").write_bytes(b"exe")
            calls.append("pyinstaller")
            return SimpleNamespace(stdout="")
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(build, "run", fake_run)
    return root, build_dir, installer_dir, output_dir, calls, commands


def test_prod_installer_rejects_prod_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="prod")))
    monkeypatch.setattr(build, "setup_venv", lambda: pytest.fail("setup must not run"))

    with pytest.raises(build.BuildError, match="Installer werden nur im Dev-Server gebaut"):
        build.prod_installer()


def test_prod_installer_rejects_dirty_tracked_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="dev")))
    monkeypatch.setattr(build, "run", lambda command, **kwargs: SimpleNamespace(stdout=" M build.py\n"))
    monkeypatch.setattr(build, "setup_venv", lambda: pytest.fail("setup must not run"))

    with pytest.raises(build.BuildError, match="Nicht committete Änderungen – zuerst committen"):
        build.prod_installer()


def test_prod_installer_builds_linux_and_skips_windows_elsewhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    root, build_dir, installer_dir, output_dir, calls, commands = _installer_build(monkeypatch, tmp_path, windows=False)

    build.prod_installer()

    linux_output = output_dir / "marathon-prod-9.8.7-linux-x64.run"
    assert linux_output.is_file()
    assert not (output_dir / "MarathonServer-Setup-9.8.7.exe").exists()
    assert not (installer_dir / "stale").exists()
    assert (installer_dir / "linux" / "wheels" / "linux-wheel.whl").is_file()
    assert calls[:2] == ["setup_venv", "build_ui"]
    assert ("download_wheels", ("linux", "x64")) in calls
    assert "Windows-Installer nur unter Windows, übersprungen" in capsys.readouterr().out
    assert all(command[:3] != ["git", "rev-parse", "HEAD"] or command[0] == "git" for command in commands)


def test_prod_installer_builds_windows_payload_and_copies_setup_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, build_dir, installer_dir, output_dir, calls, commands = _installer_build(monkeypatch, tmp_path, windows=True)

    build.prod_installer()

    exe = output_dir / "MarathonServer-Setup-9.8.7.exe"
    assert exe.read_bytes() == b"exe"
    assert (installer_dir / "windows" / "payload.zip").is_file()
    assert (output_dir / "marathon-prod-9.8.7-linux-x64.run").is_file()
    assert "setup_client_venv" in calls
    assert "pyinstaller" in calls
    pyinstaller = next(command for command in commands if "PyInstaller" in command)
    assert pyinstaller[pyinstaller.index("--name") + 1] == "MarathonServer-Setup-9.8.7"
    assert pyinstaller[pyinstaller.index("--add-data") + 1].endswith(f"payload.zip{os.pathsep}.")


def test_prod_installer_cli_dispatches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(build.sys, "argv", ["build.py", "--prod-installer"])
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(build, "prod_installer", lambda: calls.append("prod_installer"))

    assert build.main() == 0
    assert calls == ["prod_installer"]
