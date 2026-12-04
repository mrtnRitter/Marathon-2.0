import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import build


@pytest.fixture

def install_paths(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    build_dir = root / ".build"
    build_dir.mkdir()
    tools_dir = root / ".tools"
    requirements = root / "requirements"
    requirements.mkdir()
    requirement_files = [requirements / name for name in ("server.txt", "client.txt", "client-build.txt")]
    requirement_files[0].write_text("server-package==1.0\n", encoding="utf-8")
    requirement_files[1].write_text("pystray==0.19.5\nPillow==13.0.0\n", encoding="utf-8")
    requirement_files[2].write_text("client-build-package==1.0\n", encoding="utf-8")
    monkeypatch.setattr(build, "root_dir", root)
    monkeypatch.setattr(build, "build_dir", build_dir)
    monkeypatch.setattr(build, "download_dir", build_dir / "downloads")
    monkeypatch.setattr(build, "installed_wheels_dir", build_dir / "wheels", raising=False)
    monkeypatch.setattr(build, "tools_dir", tools_dir)
    monkeypatch.setattr(build, "tray_dir", tools_dir / "tray", raising=False)
    monkeypatch.setattr(build, "requirements_file", requirement_files[0])
    monkeypatch.setattr(build, "client_requirements_file", requirement_files[1])
    monkeypatch.setattr(build, "client_build_requirements_file", requirement_files[2])
    monkeypatch.setattr(build, "_offline", False, raising=False)
    return SimpleNamespace(
        root=root,
        build_dir=build_dir,
        wheels_dir=build_dir / "wheels",
        tools_dir=tools_dir,
        tray_dir=tools_dir / "tray",
        requirements=requirement_files,
    )


def set_role(monkeypatch, role):
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role=role)))


def test_install_rejects_non_prod_without_running_steps(monkeypatch):
    calls = []
    set_role(monkeypatch, "dev")
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup"))

    with pytest.raises(build.BuildError, match=r'--install ist nur für Prod \(role = "prod"\)'):
        build.install()

    assert calls == []


def test_install_requires_wheels_directory(install_paths, monkeypatch):
    paths = install_paths
    set_role(monkeypatch, "prod")
    monkeypatch.setattr(build, "setup_venv", lambda: pytest.fail("setup must not run"))

    with pytest.raises(build.BuildError, match=f"Wheels-Ordner fehlt: {paths.wheels_dir}"):
        build.install()


def test_install_offline_missing_archive_never_downloads(install_paths, monkeypatch):
    paths = install_paths
    paths.wheels_dir.mkdir()
    set_role(monkeypatch, "prod")
    monkeypatch.setattr(build, "setup_venv", lambda: None)
    monkeypatch.setattr(build, "platform_key", lambda: ("linux", "x64"))
    monkeypatch.setattr(build, "stamp_matches", lambda *args: False)
    monkeypatch.setattr(build, "write_stamp", lambda *args: None)
    downloads = []
    monkeypatch.setattr(build, "download", lambda *args: downloads.append(args))

    package_name = build.pg_packages[("linux", "x64")][0]
    archive_name = f"embedded-postgres-binaries-{package_name}-{build.pg_version}.jar"
    with pytest.raises(build.BuildError, match=re.escape(f"{archive_name} fehlt im Installer")):
        build.install()

    assert downloads == []


@pytest.mark.parametrize(
    ("windows", "expected_titles", "expected_calls"),
    [
        (
            True,
            [
                "[1/5] Python-Umgebung (.venv)",
                f"[2/5] PostgreSQL {build.pg_version} (.tools/postgres)",
                f"[3/5] Caddy {build.caddy_version} (.tools/caddy)",
                "[4/5] Datenordner (.data/postgres)",
                "[5/5] Tray (.tools/tray)",
            ],
            ["setup", "postgres", "caddy", "database", "tray"],
        ),
        (
            False,
            [
                "[1/4] Python-Umgebung (.venv)",
                f"[2/4] PostgreSQL {build.pg_version} (.tools/postgres)",
                f"[3/4] Caddy {build.caddy_version} (.tools/caddy)",
                "[4/4] Datenordner (.data/postgres)",
            ],
            ["setup", "postgres", "caddy", "database"],
        ),
    ],
)
def test_install_steps_and_offline_environment(
    install_paths, monkeypatch, capsys, windows, expected_titles, expected_calls
):
    paths = install_paths
    paths.wheels_dir.mkdir()
    set_role(monkeypatch, "prod")
    monkeypatch.setattr(build, "is_windows", windows)
    calls = []
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup"))
    monkeypatch.setattr(build, "install_postgres", lambda: calls.append("postgres"))
    monkeypatch.setattr(build, "install_caddy", lambda: calls.append("caddy"))
    monkeypatch.setattr(build, "init_database", lambda: calls.append("database"))
    monkeypatch.setattr(build, "install_tray_libraries", lambda: calls.append("tray"))
    monkeypatch.delenv("PIP_NO_INDEX", raising=False)
    monkeypatch.delenv("PIP_FIND_LINKS", raising=False)

    build.install()

    assert calls == expected_calls
    output = capsys.readouterr().out.splitlines()
    assert [line for line in output if line.startswith("[")] == expected_titles
    assert os.environ["PIP_NO_INDEX"] == "1"
    assert os.environ["PIP_FIND_LINKS"] == str(paths.wheels_dir)


@pytest.mark.parametrize(
    ("key", "platform_args", "requirement_indices"),
    [
        (("win", "x64"), ["--platform", "win_amd64"], (0, 1, 2)),
        (
            ("linux", "x64"),
            [
                "--platform", "manylinux2014_x86_64",
                "--platform", "manylinux_2_17_x86_64",
                "--platform", "manylinux_2_28_x86_64",
            ],
            (0,),
        ),
    ],
)
def test_download_wheels_uses_target_python_and_platforms(
    install_paths, monkeypatch, key, platform_args, requirement_indices
):
    paths = install_paths
    python = paths.root / ".venv" / "bin" / "python"
    target_dir = paths.root / "wheel-output"
    commands = []
    monkeypatch.setattr(build, "venv_python", lambda: python)
    monkeypatch.setattr(build, "run", lambda command, **kwargs: commands.append(command))

    build.download_wheels(target_dir, key)

    requirements = [item for index in requirement_indices for item in ("-r", str(paths.requirements[index]))]
    assert commands == [[
        str(python), "-m", "pip", "download", "--disable-pip-version-check", "-q",
        "--only-binary=:all:", "--implementation", "cp", "--python-version", "3.13",
        "--abi", "cp313", "--abi", "abi3", "--abi", "none",
        *platform_args, "-d", str(target_dir), *requirements,
    ]]


def test_fetch_python_archive_retries_bad_existing_file_and_discards_bad_download(install_paths, monkeypatch):
    paths = install_paths
    key = ("win", "x64")
    archive_name = "cpython-3.13.18+20261201-x86_64-pc-windows-msvc-install_only.tar.gz"
    archive = paths.build_dir / "downloads" / archive_name
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"old bad archive")
    monkeypatch.setattr(build, "python_packages", {key: (archive_name, "expected-sha256")})
    monkeypatch.setattr(build, "python_release_url", "https://example.invalid/releases/download/20261201")
    downloads = []

    def write_bad_archive(url, target):
        downloads.append((url, target))
        target.write_bytes(b"new bad archive")

    monkeypatch.setattr(build, "download", write_bad_archive)

    with pytest.raises(
        build.BuildError,
        match=re.escape(f"Prüfsumme von {archive_name} stimmt nicht, Download verworfen"),
    ):
        build.fetch_python_archive(key)

    assert downloads == [(
        "https://example.invalid/releases/download/20261201/"
        "cpython-3.13.18%2B20261201-x86_64-pc-windows-msvc-install_only.tar.gz",
        archive,
    )]
    assert not archive.exists()


def test_update_package_downloads_wheels_for_both_targets_in_one_directory(install_paths, monkeypatch):
    paths = install_paths
    update_dir = paths.build_dir / "update"
    monkeypatch.setattr(build, "update_build_dir", update_dir, raising=False)
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="dev")))
    monkeypatch.setattr(build, "run", lambda command, **kwargs: SimpleNamespace(
        stdout="\n" if command[:3] == ["git", "status", "--porcelain"] else f"{'a' * 40}\n"
    ) if command[0] == "git" else SimpleNamespace(stdout=""))
    monkeypatch.setattr(build, "setup_venv", lambda: None)
    monkeypatch.setattr(build, "build_ui", lambda: None)
    wheel_calls = []
    monkeypatch.setattr(build, "download_wheels", lambda target, key: wheel_calls.append((target, key)), raising=False)
    monkeypatch.setattr(build, "_update_package_files", lambda: ["build.py"])
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")

    build.update_package()

    assert wheel_calls == [(update_dir / "wheels", key) for key in build.target_keys]


def test_install_tray_libraries_uses_pins_and_local_wheels(install_paths, monkeypatch):
    paths = install_paths
    commands = []
    monkeypatch.setattr(build, "is_windows", True)
    monkeypatch.setattr(build, "run", lambda command, **kwargs: commands.append(command))
    monkeypatch.setattr(build, "stamp_matches", lambda *args: False)

    build.install_tray_libraries()

    assert commands == [[
        sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q",
        "--no-index", "--find-links", str(paths.wheels_dir), "--target", str(paths.tray_dir),
        "pystray==0.19.5", "Pillow==13.0.0",
    ]]


def test_install_tray_libraries_skips_when_pins_are_unchanged(install_paths, monkeypatch):
    calls = []
    monkeypatch.setattr(build, "is_windows", True)
    monkeypatch.setattr(build, "stamp_matches", lambda name, value: calls.append((name, value)) or True)
    monkeypatch.setattr(build, "run", lambda *args, **kwargs: pytest.fail("pip must not run"))

    build.install_tray_libraries()

    assert calls == [("tray-libraries", "pystray==0.19.5\nPillow==13.0.0")]


def test_install_cli_dispatches_mode(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["build.py", "--install"])
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(build, "install", lambda: calls.append("install"))

    assert build.main() == 0
    assert calls == ["install"]


def test_install_cli_is_mutually_exclusive(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["build.py", "--install", "--client"])

    with pytest.raises(SystemExit) as error:
        build.main()

    assert error.value.code == 2


def test_install_tray_libraries_requires_both_pins(install_paths, monkeypatch):
    paths = install_paths
    paths.requirements[1].write_text("pystray==0.19.5\n", encoding="utf-8")
    monkeypatch.setattr(build, "is_windows", True)
    monkeypatch.setattr(build, "run", lambda *args, **kwargs: pytest.fail("pip must not run"))

    with pytest.raises(build.BuildError, match="Pins für pystray und Pillow"):
        build.install_tray_libraries()
