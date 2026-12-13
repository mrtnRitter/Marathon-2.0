import hashlib
import json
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
    client_package_dir = root / ".data" / "client"
    runtime_publish_dir = root / ".data" / "client-tools" / "marathon-runtime"
    monkeypatch.setattr(build, "client_package_dir", client_package_dir)
    monkeypatch.setattr(build, "runtime_publish_dir", runtime_publish_dir)
    return SimpleNamespace(
        root=root,
        build_dir=build_dir,
        update_dir=update_dir,
        static_dir=static_dir,
        requirement_files=requirement_files,
        client_package_dir=client_package_dir,
        runtime_publish_dir=runtime_publish_dir,
    )


def _config(*, role="dev", sign_command=()):
    return SimpleNamespace(
        instance=SimpleNamespace(role=role),
        client_build=SimpleNamespace(sign_command=sign_command),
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
    monkeypatch.setattr(build, "load_server_config", lambda: _config())

    with pytest.raises(build.BuildError, match="Nicht committete Änderungen – zuerst committen"):
        build.update_package()


def test_update_package_downloads_wheels_filters_files_and_builds_package(update_paths, monkeypatch, capsys):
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
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    monkeypatch.setattr(build, "is_windows", False)
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "release_version", "9.8.7")
    wheel_calls = []
    monkeypatch.setattr(build, "download_wheels", lambda target, key: wheel_calls.append((target, key)), raising=False)
    paths.update_dir.mkdir(parents=True)
    (paths.update_dir / "old.txt").write_text("old", encoding="utf-8")

    build.update_package()

    assert calls == ["setup_venv", "build_ui"]
    assert wheel_calls == [(paths.update_dir / "wheels", key) for key in build.target_keys]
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
    assert "--client" not in package_command and "--client-tools" not in package_command
    assert "  Hinweis: Kein Worker-Client im Paket (nur unter Windows baubar)" in capsys.readouterr().out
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
def test_update_finish_uses_local_wheels_migrates_and_falls_back_without_client(
    update_paths, monkeypatch, capsys, windows,
):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    calls = []
    monkeypatch.setattr(build, "is_windows", windows)
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "load_server_config", lambda: pytest.fail("update finish must not read server settings"))
    monkeypatch.setattr(
        build, "build_client",
        lambda *, strict=False, include_runtime=True: calls.append(
            ("build_client", strict) if include_runtime else ("build_client", strict, include_runtime)
        ),
    )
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
        assert capsys.readouterr().out == "  Kein Worker-Client im Update-Paket, vorhandener bleibt\n"


def test_update_finish_without_runtime_keeps_installed_runtime(update_paths, monkeypatch, capsys):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir(parents=True)
    runtime_dir = paths.runtime_publish_dir
    runtime_dir.mkdir(parents=True)
    runtime_manifest = runtime_dir / "runtime.json"
    runtime_manifest.write_text('{"version":"1.2.3"}\n', encoding="utf-8")
    _write_client_package(paths)
    _prepare_update_finish(monkeypatch, paths, windows=False)
    monkeypatch.setattr(build, "publish_runtime", lambda *_: pytest.fail("must keep the installed runtime"))

    build.update_finish(wheels_dir)

    assert runtime_manifest.read_text(encoding="utf-8") == '{"version":"1.2.3"}\n'
    assert "  Hinweis: Keine Laufzeit im Paket; Worker-Clients erhalten sie mit dem nächsten Update" in capsys.readouterr().out


def test_no_runtime_cli_option_requires_update_package_and_is_in_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["build.py", "--no-runtime"])
    monkeypatch.setattr(build, "check_python", lambda: pytest.fail("validate before setup"))

    assert build.main() == 1
    assert capsys.readouterr().err.strip() == "Fehler: --no-runtime gilt nur mit --update-package"

    monkeypatch.setattr(sys, "argv", ["build.py", "--help"])
    with pytest.raises(SystemExit) as error:
        build.main()
    assert error.value.code == 0
    assert "--no-runtime" in capsys.readouterr().out


def test_update_package_no_runtime_omits_runtime_build_and_package_argument(
    update_paths, monkeypatch, capsys,
):
    paths = update_paths
    sign_command = ["sign-tool", "{file}"]
    monkeypatch.setattr(build, "load_server_config", lambda: _config(sign_command=sign_command))
    monkeypatch.setattr(build, "is_windows", True)
    commands, _ = _mock_git_and_run(monkeypatch, paths)
    monkeypatch.setattr(build, "check_python", lambda: None)

    def fake_build_client_exe(command, work_dir):
        assert command == sign_command
        exe = work_dir / "dist" / "MarathonWorker.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"worker client")
        return exe

    monkeypatch.setattr(build, "_build_client_exe", fake_build_client_exe)
    monkeypatch.setattr(build, "build_runtime", lambda *_: pytest.fail("runtime build must be skipped"))
    monkeypatch.setattr(sys, "argv", ["build.py", "--update-package", "--no-runtime"])

    assert build.main() == 0

    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    assert "--client" in package_command
    assert "--client-tools" not in package_command
    assert json.loads((paths.update_dir / "client" / "client.json").read_text(encoding="utf-8")) == {
        "version": build.release_version,
        "sha256": hashlib.sha256(b"worker client").hexdigest(),
    }
    output = capsys.readouterr().out
    assert "  Worker-Client {0} im Paket".format(build.release_version) in output
    assert "  Hinweis: Keine Laufzeit im Paket (--no-runtime)" in output


def _write_client_package(paths, *, server_url=None, manifest=None):
    client_dir = paths.root / "client"
    client_dir.mkdir(parents=True, exist_ok=True)
    exe_path = client_dir / "MarathonWorker.exe"
    exe_bytes = b"packaged worker executable"
    exe_path.write_bytes(exe_bytes)
    package_manifest = {
        "version": "2.0.0",
        "sha256": hashlib.sha256(exe_bytes).hexdigest(),
    }
    if server_url is not None:
        package_manifest["server_url"] = server_url
        package_manifest["root_ca_sha256"] = "legacy-root-hash"
    if manifest is not None:
        package_manifest.update(manifest)
    (client_dir / "client.json").write_text(json.dumps(package_manifest), encoding="utf-8")
    return client_dir, package_manifest


def _prepare_update_finish(monkeypatch, paths, *, windows):
    calls = []
    monkeypatch.setattr(build, "is_windows", windows)
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    monkeypatch.setattr(
        build, "build_client",
        lambda *, strict=False, include_runtime=True: calls.append(
            ("build_client", strict) if include_runtime else ("build_client", strict, include_runtime)
        ),
    )
    monkeypatch.delenv("PIP_NO_INDEX", raising=False)
    monkeypatch.delenv("PIP_FIND_LINKS", raising=False)
    return calls


def test_update_finish_installs_packaged_runtime(update_paths, monkeypatch):
    paths = update_paths
    package_dir = paths.root / "staged"
    wheels_dir = package_dir / "wheels"
    runtime_dir = package_dir / "client-tools" / "marathon-runtime"
    wheels_dir.mkdir(parents=True)
    runtime_dir.mkdir(parents=True)
    package_version = build.release_version
    (package_dir / "manifest.json").write_text(json.dumps({"version": package_version}), encoding="utf-8")
    (runtime_dir / "runtime.json").write_text(json.dumps({"version": package_version}), encoding="utf-8")
    _write_client_package(paths)
    calls = _prepare_update_finish(monkeypatch, paths, windows=False)
    published = []
    monkeypatch.setattr(build, "publish_runtime", lambda source: published.append(Path(source)))

    build.update_finish(wheels_dir)

    assert published == [runtime_dir]
    assert calls == [
        "setup_venv",
        ([str(paths.root / ".venv" / "bin" / "python"), "-m", "marathon.server.db", "upgrade"], {}),
    ]


def test_install_packaged_client_ignores_legacy_server_url(update_paths, monkeypatch, capsys):
    paths = update_paths
    client_dir, _ = _write_client_package(paths, server_url="https://different.example.test")

    assert build.install_packaged_client(client_dir) is True
    installed_manifest = json.loads((paths.client_package_dir / "client.json").read_text(encoding="utf-8"))
    assert installed_manifest == {
        "version": "2.0.0",
        "sha256": hashlib.sha256((client_dir / "MarathonWorker.exe").read_bytes()).hexdigest(),
    }
    assert "  Worker-Client 2.0.0 aus dem Update-Paket übernommen" in capsys.readouterr().out


@pytest.mark.parametrize("invalid_package", ["json", "utf8", "hash", "missing-field", "wrong-type", "missing-exe"])
def test_install_packaged_client_rejects_damaged_package(update_paths, monkeypatch, invalid_package):
    paths = update_paths
    client_dir, manifest = _write_client_package(paths)
    manifest_path = client_dir / "client.json"
    if invalid_package == "json":
        manifest_path.write_text("{broken", encoding="utf-8")
    elif invalid_package == "utf8":
        manifest_path.write_bytes(b"\xff")
    elif invalid_package == "hash":
        manifest["sha256"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif invalid_package == "missing-field":
        del manifest["version"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif invalid_package == "wrong-type":
        manifest["sha256"] = None
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    else:
        (client_dir / "MarathonWorker.exe").unlink()

    with pytest.raises(build.BuildError, match="Worker-Client im Update-Paket ist beschädigt"):
        build.install_packaged_client(client_dir)


def test_install_packaged_client_wraps_file_read_errors_as_damage(update_paths, monkeypatch):
    paths = update_paths
    client_dir, _ = _write_client_package(paths)
    original_file_hash = build.file_hash

    def fail_hash(path):
        if path.name == "MarathonWorker.exe":
            raise OSError("unreadable")
        return original_file_hash(path)

    monkeypatch.setattr(build, "file_hash", fail_hash)
    with pytest.raises(build.BuildError, match="Worker-Client im Update-Paket ist beschädigt"):
        build.install_packaged_client(client_dir)


def test_install_packaged_client_cleans_temp_files_if_manifest_replace_fails(update_paths, monkeypatch):
    paths = update_paths
    client_dir, _ = _write_client_package(paths)
    paths.client_package_dir.mkdir(parents=True)
    target_exe = paths.client_package_dir / "MarathonWorker.exe"
    target_manifest = paths.client_package_dir / "client.json"
    target_exe.write_bytes(b"old executable")
    target_manifest.write_text('{"old": true}', encoding="utf-8")
    original_replace = os.replace
    destinations = []

    def fail_manifest_replace(source, destination):
        destination = Path(destination)
        destinations.append(destination)
        if destination == target_manifest:
            raise OSError("manifest rename failed")
        original_replace(source, destination)

    monkeypatch.setattr(build.os, "replace", fail_manifest_replace)

    with pytest.raises(OSError, match="manifest rename failed"):
        build.install_packaged_client(client_dir)

    assert destinations == [target_exe, target_manifest]
    assert target_exe.read_bytes() == (client_dir / "MarathonWorker.exe").read_bytes()
    assert target_manifest.read_text(encoding="utf-8") == '{"old": true}'
    assert not (paths.client_package_dir / ".MarathonWorker.exe.tmp").exists()
    assert not (paths.client_package_dir / ".client.json.tmp").exists()


def test_update_finish_cli_exits_one_for_corrupt_packaged_client(update_paths, monkeypatch, capsys):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    client_dir, _ = _write_client_package(paths)
    (client_dir / "client.json").write_text("{broken", encoding="utf-8")
    _prepare_update_finish(monkeypatch, paths, windows=False)
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(sys, "argv", ["build.py", "--update-finish", "--wheels", str(wheels_dir)])

    assert build.main() == 1
    assert "Fehler: Worker-Client im Update-Paket ist beschädigt" in capsys.readouterr().err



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


def test_update_package_without_windows_omits_client_and_runtime(update_paths, monkeypatch, capsys):
    paths = update_paths
    commands, _ = _mock_git_and_run(monkeypatch, paths)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    monkeypatch.setattr(build, "is_windows", False)
    monkeypatch.setattr(build, "build_runtime", lambda *_: pytest.fail("runtime must not build"))

    build.update_package()

    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    assert "--client" not in package_command
    assert "--client-tools" not in package_command
    assert not (paths.update_dir / "client").exists()
    assert not (paths.update_dir / "client-tools").exists()
    assert "  Hinweis: Kein Worker-Client im Paket (nur unter Windows baubar)" in capsys.readouterr().out


def test_update_package_builds_generic_client_and_runtime_on_windows(update_paths, monkeypatch, capsys):
    paths = update_paths
    commands, _ = _mock_git_and_run(monkeypatch, paths)
    sign_command = ["sign-tool", "--input", "{file}"]
    monkeypatch.setattr(build, "load_server_config", lambda: _config(sign_command=sign_command))
    monkeypatch.setattr(build, "is_windows", True)
    runtime_builds = []

    def fake_build_client_exe(command, work_dir):
        assert command == sign_command
        assert work_dir == paths.build_dir / "update-client"
        exe = work_dir / "dist" / "MarathonWorker.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"generic worker executable")
        return exe

    monkeypatch.setattr(build, "_build_client_exe", fake_build_client_exe)
    monkeypatch.setattr(build, "build_runtime", lambda target: runtime_builds.append(Path(target)))

    build.update_package()

    client_dir = paths.update_dir / "client"
    exe = client_dir / "MarathonWorker.exe"
    manifest = json.loads((client_dir / "client.json").read_text(encoding="utf-8"))
    assert exe.read_bytes() == b"generic worker executable"
    assert manifest == {"version": build.release_version, "sha256": hashlib.sha256(exe.read_bytes()).hexdigest()}
    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    assert "--client" in package_command
    assert package_command[package_command.index("--client") + 1] == str(client_dir)
    assert "--client-tools" in package_command
    assert runtime_builds == [paths.update_dir / "client-tools" / "marathon-runtime"]
    assert "  Worker-Client {0} im Paket".format(build.release_version) in capsys.readouterr().out
