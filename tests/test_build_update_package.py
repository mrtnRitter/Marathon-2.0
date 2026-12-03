import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import build


COMMIT = "a" * 40


@pytest.fixture

def update_paths(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    requirements = root / "requirements"
    requirements.mkdir()
    requirement_files = [requirements / name for name in ("server.txt", "client.txt", "client-build.txt")]
    for path in requirement_files:
        path.write_text("package==1.0\n", encoding="utf-8")
    build_dir = root / ".build"
    update_dir = build_dir / "update"
    static_dir = root / "marathon" / "server" / "static"
    static_dir.mkdir(parents=True)
    (static_dir / "index.html").write_text("ui", encoding="utf-8")
    monkeypatch.setattr(build, "root_dir", root)
    monkeypatch.setattr(build, "build_dir", build_dir)
    monkeypatch.setattr(build, "update_build_dir", update_dir, raising=False)
    monkeypatch.setattr(build, "static_dir", static_dir)
    monkeypatch.setattr(build, "signing_key_file", root / ".data" / "signing" / "package_ed25519.pem", raising=False)
    monkeypatch.setattr(build, "package_out_dir", root / ".data" / "packages" / "out", raising=False)
    monkeypatch.setattr(build, "requirements_file", requirement_files[0])
    monkeypatch.setattr(build, "client_requirements_file", requirement_files[1])
    monkeypatch.setattr(build, "client_build_requirements_file", requirement_files[2])
    return SimpleNamespace(
        root=root,
        build_dir=build_dir,
        update_dir=update_dir,
        static_dir=static_dir,
        requirement_files=requirement_files,
    )


def _mock_git_and_run(monkeypatch, paths, *, status="", tracked=None):
    commands = []
    tracked = tracked or ["build.py", ".data/signing/package_ed25519.pem", ".monarch/state", "marathon/__pycache__/secret.pyc", "marathon/server/app.py"]

    def fake_run(command, **kwargs):
        commands.append((command, kwargs))
        if command[:3] == ["git", "status", "--porcelain"]:
            return SimpleNamespace(stdout=status)
        if command[:3] == ["git", "rev-parse", "HEAD"]:
            return SimpleNamespace(stdout=f"{COMMIT}\n")
        if command[:3] == ["git", "ls-files", "-z"]:
            return SimpleNamespace(stdout="\0".join(tracked) + "\0")
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(build, "run", fake_run)
    calls = []
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "build_ui", lambda: calls.append("build_ui"))
    return commands, calls


def test_update_package_rejects_prod_role(update_paths, monkeypatch):
    paths = update_paths
    _mock_git_and_run(monkeypatch, paths)
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="prod")))

    with pytest.raises(build.BuildError, match="Update-Pakete werden nur im Dev-Server gebaut"):
        build.update_package()


def test_update_package_rejects_dirty_tracked_files(update_paths, monkeypatch):
    paths = update_paths
    _mock_git_and_run(monkeypatch, paths, status=" M build.py\n")
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="dev")))

    with pytest.raises(build.BuildError, match="Nicht committete Änderungen – zuerst committen"):
        build.update_package()


def test_update_package_downloads_wheels_filters_files_and_builds_package(update_paths, monkeypatch):
    paths = update_paths
    (paths.static_dir / "untracked.js").write_text("ui asset", encoding="utf-8")
    commands, calls = _mock_git_and_run(
        monkeypatch,
        paths,
        tracked=[
            "build.py", ".data/signing/package_ed25519.pem", ".monarch/state", ".venv/pyvenv.cfg",
            ".tools/tool", ".build/file", ".cert/cert", "marathon/__pycache__/secret.pyc",
            "marathon/server/app.py", "marathon/server/static/index.html", "marathon/server/bytecode.pyc",
        ],
    )
    monkeypatch.setattr(build, "load_server_config", lambda: SimpleNamespace(instance=SimpleNamespace(role="dev")))
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "release_version", "9.8.7")
    paths.update_dir.mkdir(parents=True)
    (paths.update_dir / "old.txt").write_text("old", encoding="utf-8")

    build.update_package()

    assert calls == ["setup_venv", "build_ui"]
    pip_command = next(command for command, _ in commands if "download" in command)
    assert pip_command == [
        str(paths.root / ".venv" / "bin" / "python"), "-m", "pip", "download",
        "--disable-pip-version-check", "-q", "--only-binary=:all:", "-d", str(paths.update_dir / "wheels"),
        "-r", str(paths.requirement_files[0]), "-r", str(paths.requirement_files[1]),
        "-r", str(paths.requirement_files[2]),
    ]
    files = (paths.update_dir / "files.txt").read_text(encoding="utf-8").splitlines()
    assert files == ["build.py", "marathon/server/app.py", "marathon/server/static/index.html", "marathon/server/static/untracked.js"]
    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    assert package_command == [
        str(paths.root / ".venv" / "bin" / "python"), "-m", "marathon.packaging", "build",
        "--version", "9.8.7", "--commit", COMMIT, "--root", str(paths.root), "--files", str(paths.update_dir / "files.txt"),
        "--wheels", str(paths.update_dir / "wheels"), "--key", str(paths.root / ".data" / "signing" / "package_ed25519.pem"),
        "--out", str(paths.root / ".data" / "packages" / "out"),
    ]
    assert not (paths.update_dir / "old.txt").exists()
    git_calls = [command for command, kwargs in commands if command[0] == "git"]
    assert all(kwargs.get("capture_output") for command, kwargs in commands if command[0] == "git")
    assert git_calls == [
        ["git", "status", "--porcelain", "--untracked-files=no"],
        ["git", "rev-parse", "HEAD"],
        ["git", "ls-files", "-z"],
    ]


def test_package_key_calls_key_cli(update_paths, monkeypatch):
    paths = update_paths
    calls = []
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append(command))

    build.package_key()

    assert calls == [
        "setup_venv",
        [str(paths.root / ".venv" / "bin" / "python"), "-m", "marathon.packaging", "key", "--key", str(paths.root / ".data" / "signing" / "package_ed25519.pem")],
    ]


@pytest.mark.parametrize("windows", [False, True])
def test_update_finish_uses_local_wheels_migrates_and_builds_client(update_paths, monkeypatch, capsys, windows):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    calls = []
    monkeypatch.setattr(build, "is_windows", windows)
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "build_client", lambda *, strict=False: calls.append(("build_client", strict)))
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    monkeypatch.delenv("PIP_NO_INDEX", raising=False)
    monkeypatch.delenv("PIP_FIND_LINKS", raising=False)

    build.update_finish(wheels_dir)

    assert os.environ["PIP_NO_INDEX"] == "1"
    assert os.environ["PIP_FIND_LINKS"] == str(wheels_dir)
    assert calls == [
        "setup_venv",
        ([str(paths.root / ".venv" / "bin" / "python"), "-m", "marathon.server.db", "upgrade"], {}),
        *( [("build_client", True)] if windows else [] ),
    ]
    if not windows:
        assert "Worker-Client nur unter Windows, übersprungen" in capsys.readouterr().out


def test_update_finish_requires_existing_wheels_directory(update_paths, monkeypatch):
    paths = update_paths
    monkeypatch.setattr(build, "setup_venv", lambda: pytest.fail("setup must not run"))

    with pytest.raises(build.BuildError, match=f"Wheels-Ordner fehlt: {paths.root / 'missing'}"):
        build.update_finish(paths.root / "missing")


def test_wheels_option_requires_update_finish(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["build.py", "--wheels", "offline-wheels"])

    with pytest.raises(SystemExit) as error:
        build.main()

    assert error.value.code == 2


@pytest.mark.parametrize("arguments", [["--package-key", "--update-package"], ["--update-package", "--update-finish", "--wheels", "wheels"]])
def test_update_modes_are_mutually_exclusive(monkeypatch, arguments):
    monkeypatch.setattr(sys, "argv", ["build.py", *arguments])

    with pytest.raises(SystemExit) as error:
        build.main()

    assert error.value.code == 2


def test_update_finish_cli_requires_wheels(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["build.py", "--update-finish"])

    with pytest.raises(SystemExit) as error:
        build.main()

    assert error.value.code == 2


@pytest.mark.parametrize(
    ("arguments", "function_name"),
    [(["--package-key"], "package_key"), (["--update-package"], "update_package")],
)
def test_package_cli_dispatches_mode(monkeypatch, arguments, function_name):
    calls = []
    monkeypatch.setattr(sys, "argv", ["build.py", *arguments])
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(build, function_name, lambda: calls.append(function_name))

    assert build.main() == 0
    assert calls == [function_name]


def test_update_finish_cli_dispatches_wheels(monkeypatch, tmp_path):
    wheels_dir = tmp_path / "wheels"
    calls = []
    monkeypatch.setattr(sys, "argv", ["build.py", "--update-finish", "--wheels", str(wheels_dir)])
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(build, "update_finish", lambda value: calls.append(value))

    assert build.main() == 0
    assert calls == [wheels_dir]
