import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text

import pytest
import build
from marathon.server.db.__main__ import main as db_main



def _patch_paths(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    build_dir = root / ".build"
    client_venv_dir = build_dir / "client-venv"
    client_build_dir = build_dir / "client"
    client_package_dir = root / ".data" / "client"
    requirements_dir = root / "requirements"
    requirements_dir.mkdir()
    client_requirements_file = requirements_dir / "client.txt"
    client_build_requirements_file = requirements_dir / "client-build.txt"
    runtime_requirements_file = requirements_dir / "runtime.txt"
    client_requirements_file.write_text("pystray==0.19.5\n", encoding="utf-8")
    client_build_requirements_file.write_text("pyinstaller==6.22.3\n", encoding="utf-8")
    runtime_requirements_file.write_text("numpy==2.3.5\n", encoding="utf-8")
    for name, value in {
        "root_dir": root,
        "build_dir": build_dir,
        "client_venv_dir": client_venv_dir,
        "client_build_dir": client_build_dir,
        "client_runtime_build_dir": build_dir / "client-tools" / "marathon-runtime",
        "runtime_publish_dir": root / ".data" / "client-tools" / "marathon-runtime",
        "runtime_embed_dir": root / ".tools" / "python-embed",
        "runtime_requirements_file": runtime_requirements_file,
        "client_package_dir": client_package_dir,
        "client_requirements_file": client_requirements_file,
        "client_build_requirements_file": client_build_requirements_file,
        "required_files": (),
    }.items():
        monkeypatch.setattr(build, name, value)
    monkeypatch.setattr(build, "is_windows", True)
    return SimpleNamespace(
        root=root,
        build_dir=build_dir,
        client_venv_dir=client_venv_dir,
        client_build_dir=client_build_dir,
        client_runtime_build_dir=build_dir / "client-tools" / "marathon-runtime",
        runtime_publish_dir=root / ".data" / "client-tools" / "marathon-runtime",
        client_package_dir=client_package_dir,
        client_requirements_file=client_requirements_file,
        client_build_requirements_file=client_build_requirements_file,
    )


def _config(*, sign_command=()):
    return SimpleNamespace(client_build=SimpleNamespace(sign_command=sign_command))


def _fake_client_run(paths, monkeypatch, *, sign_error=None, runtime_calls=None, publish_calls=None):
    commands = []
    runtime_calls = [] if runtime_calls is None else runtime_calls
    publish_calls = [] if publish_calls is None else publish_calls
    monkeypatch.setattr(build, "build_runtime", lambda target: runtime_calls.append(Path(target)))
    monkeypatch.setattr(build, "publish_runtime", lambda source: publish_calls.append(Path(source)))

    def fake_run(command, cwd=build.root_dir, env=None, timeout=build.command_timeout, capture_output=False):
        commands.append(command)
        if command[:3] == [sys.executable, "-m", "venv"]:
            python = build.client_venv_python()
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()
            return None
        if "PyInstaller" in command:
            dist = Path(command[command.index("--distpath") + 1])
            dist.mkdir(parents=True, exist_ok=True)
            (dist / "MarathonWorker.exe").write_bytes(b"test executable")
        if command and command[0] == "sign-tool" and sign_error:
            raise build.BuildError(sign_error)
        return None

    monkeypatch.setattr(build, "run", fake_run)
    return commands



def test_new_client_venv_installs_requirements_even_when_stamp_matches(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    requirements_hash = build.client_requirements_hash()
    build.write_stamp("client-requirements", requirements_hash)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if command[:3] == [sys.executable, "-m", "venv"]:
            python = build.client_venv_python()
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()

    monkeypatch.setattr(build, "run", fake_run)
    build.setup_client_venv()

    assert commands[0][:3] == [sys.executable, "-m", "venv"]
    assert any("pip" in command and "install" in command for command in commands)
    assert build.stamp_matches("client-requirements", requirements_hash)


def test_full_build_skips_client_on_linux_and_still_finishes(tmp_path, monkeypatch, capsys):
    _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "is_windows", False)
    monkeypatch.setattr(build, "steps", (("Worker-Client (.data/client)", build.build_client),))

    monkeypatch.setattr(sys, "argv", ["build.py"])
    assert build.main() == 0

    output = capsys.readouterr().out
    assert "nur unter Windows, übersprungen" in output
    assert "Fertig. Starten mit: python run.py" in output


def test_client_only_fails_off_windows(tmp_path, monkeypatch, capsys):
    _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "is_windows", False)

    monkeypatch.setattr(sys, "argv", ["build.py", "--client"])
    assert build.main() == 1
    assert "Fehler: Der Worker-Client lässt sich nur unter Windows bauen." in capsys.readouterr().err



def test_pyinstaller_command_excludes_module_submodules(tmp_path, monkeypatch, capsys):
    paths = _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "load_server_config", lambda: _config(sign_command=("sign-tool", "--input", "{file}")))
    runtime_calls = []
    publish_calls = []
    commands = _fake_client_run(
        paths, monkeypatch, runtime_calls=runtime_calls, publish_calls=publish_calls,
    )

    build.build_client()

    command = next(command for command in commands if "PyInstaller" in command)
    assert command == [
        str(build.client_venv_python()), "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "MarathonWorker", "--distpath", str(paths.client_build_dir / "dist"),
        "--workpath", str(paths.client_build_dir / "work"), "--specpath", str(paths.client_build_dir),
        "--icon", str(paths.root / "marathon" / "common" / "marathon.ico"),
        "--add-data", f"{paths.root / 'marathon' / 'common' / 'marathon.ico'}{build.os.pathsep}marathon/common",
        "--paths", str(paths.root), "--hidden-import", "pystray._win32",
        "--version-file", str(paths.client_build_dir / "version_info.txt"),
        str(paths.root / "marathon" / "client" / "__main__.py"),
    ]
    assert "--collect-submodules" not in command
    assert runtime_calls == [paths.client_runtime_build_dir]
    assert publish_calls == [paths.client_runtime_build_dir]
    assert ["sign-tool", "--input", str(paths.client_build_dir / "dist" / "MarathonWorker.exe")] in commands
    version_info = (paths.client_build_dir / "version_info.txt").read_text(encoding="utf-8")
    for value in ("StringStruct('CompanyName', 'Marathon')", "StringStruct('ProductName', 'Marathon-Worker')",
                  "StringStruct('FileDescription', 'Marathon-Worker')",
                  f"StringStruct('FileVersion', '{build.release_version}')",
                  f"StringStruct('ProductVersion', '{build.release_version}')",
                  "StringStruct('OriginalFilename', 'MarathonWorker.exe')"):
        assert value in version_info
    assert "Worker-Client bereit: .data/client/MarathonWorker.exe" in capsys.readouterr().out
    exe = paths.client_package_dir / "MarathonWorker.exe"
    assert exe.read_bytes() == b"test executable"
    manifest = json.loads((paths.client_package_dir / "client.json").read_text(encoding="utf-8"))
    assert manifest == {
        "version": build.release_version,
        "sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
    }


def test_signing_failure_is_reported(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "load_server_config", lambda: _config(sign_command=("sign-tool", "{file}")))
    _fake_client_run(paths, monkeypatch, sign_error="signer returned 2")

    with pytest.raises(build.BuildError, match="Signieren fehlgeschlagen: signer returned 2"):
        build.build_client()


def test_unsigned_client_prints_warning(tmp_path, monkeypatch, capsys):
    paths = _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    _fake_client_run(paths, monkeypatch)

    build.build_client()

    assert "Hinweis: Worker-Client ist nicht signiert ([client_build] sign_command leer); Windows zeigt beim Start eine Warnung." in capsys.readouterr().out



def test_proxy_info_reads_persisted_settings_without_migration_or_seed(tmp_path, db_engine, db_config, capsys):
    config, password = db_config
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES (:key, CAST(:value AS jsonb))"),
            [
                {"key": "proxy.public_url", "value": '"https://saved.example.test"'},
                {"key": "proxy.builtin", "value": "true"},
            ],
        )
    config_file = tmp_path / "server.toml"
    config_file.write_text(
        f'host = "127.0.0.1"\nport = 8080\n\n[database]\nhost = "{config.host}"\n'
        f'port = {config.port}\nname = "{config.name}"\nuser = "{config.user}"\n',
        encoding="utf-8",
    )
    password_file = tmp_path / "postgres.pass"
    password_file.write_text(password, encoding="utf-8")

    result = db_main(["proxy-info"], config_file=config_file, password_file=password_file)

    captured = capsys.readouterr()
    assert result == 0
    assert captured.out == '{"public_url": "https://saved.example.test", "builtin": true}\n'
    assert captured.err == ""


def _prepare_client_sources(paths):
    for name in ("client", "worker", "common", "modules"):
        source_dir = paths.root / "marathon" / name
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "source.py").write_text(f"{name} source\n", encoding="utf-8")
    (paths.root / "marathon" / "common" / "marathon.ico").write_bytes(b"initial icon")


def test_client_skipped_when_unchanged(tmp_path, monkeypatch, capsys):
    paths = _patch_paths(tmp_path, monkeypatch)
    _prepare_client_sources(paths)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    runtime_calls = []
    publish_calls = []
    commands = _fake_client_run(paths, monkeypatch, runtime_calls=runtime_calls, publish_calls=publish_calls)

    build.build_client()
    pyinstaller_count = sum("PyInstaller" in command for command in commands)
    (paths.client_build_dir / "dist").mkdir(parents=True, exist_ok=True)
    (paths.client_build_dir / "dist" / "stale.txt").write_text("keep on skip", encoding="utf-8")
    build.build_client()

    assert (paths.client_build_dir / "dist" / "stale.txt").is_file()
    assert runtime_calls == [paths.client_runtime_build_dir, paths.client_runtime_build_dir]
    assert publish_calls == [paths.client_runtime_build_dir, paths.client_runtime_build_dir]
    assert pyinstaller_count == 1
    assert sum("PyInstaller" in command for command in commands) == pyinstaller_count
    assert "Worker-Client aktuell, übersprungen" in capsys.readouterr().out


def test_client_rebuilt_when_source_changes(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    _prepare_client_sources(paths)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    commands = _fake_client_run(paths, monkeypatch)

    build.build_client()
    (paths.root / "marathon" / "worker" / "source.py").write_text("changed source\n", encoding="utf-8")
    build.build_client()
    (paths.root / "marathon" / "common" / "marathon.ico").write_bytes(b"changed icon")
    build.build_client()

    assert sum("PyInstaller" in command for command in commands) == 3


def test_client_rebuilt_when_exe_missing(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    _prepare_client_sources(paths)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    commands = _fake_client_run(paths, monkeypatch)

    build.build_client()
    (paths.client_package_dir / "MarathonWorker.exe").unlink()
    build.build_client()

    assert sum("PyInstaller" in command for command in commands) == 2


def test_client_only_always_builds(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    _prepare_client_sources(paths)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    commands = _fake_client_run(paths, monkeypatch)

    build.build_client()
    build.build_client(strict=True)

    assert sum("PyInstaller" in command for command in commands) == 2


def test_client_stamp_is_not_written_when_publication_fails(tmp_path, monkeypatch):
    _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    _fake_client_run(build, monkeypatch)

    def fail_publish(*args, **kwargs):
        raise build.BuildError("publication failed")

    monkeypatch.setattr(build, "publish_client", fail_publish)
    expected_hash = build.client_build_hash([])

    with pytest.raises(build.BuildError, match="publication failed"):
        build.build_client()

    assert not build.stamp_matches("client", expected_hash)
    assert (build.client_build_dir / "dist" / "MarathonWorker.exe").is_file()


def test_client_hash_ignores_source_enumeration_order(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    _prepare_client_sources(paths)
    source_dirs = {paths.root / "marathon" / name for name in ("client", "worker", "common", "modules")}
    for source_dir in source_dirs:
        (source_dir / "second.py").write_text("second source\n", encoding="utf-8")

    original_rglob = Path.rglob

    def reverse_source_files(path, pattern):
        files = list(original_rglob(path, pattern))
        if path in source_dirs:
            files.reverse()
        return iter(files)

    monkeypatch.setattr(Path, "rglob", reverse_source_files)
    reversed_hash = build.client_build_hash([])
    monkeypatch.setattr(Path, "rglob", original_rglob)
    natural_hash = build.client_build_hash([])

    assert reversed_hash == natural_hash



def test_client_hash_is_independent_of_server_settings(tmp_path, monkeypatch):
    paths = _patch_paths(tmp_path, monkeypatch)
    _prepare_client_sources(paths)
    monkeypatch.setattr(
        build, "load_server_config",
        lambda: SimpleNamespace(proxy=SimpleNamespace(public_url="https://one.example.test", builtin=True)),
    )
    first_hash = build.client_build_hash([])
    monkeypatch.setattr(
        build, "load_server_config",
        lambda: SimpleNamespace(proxy=SimpleNamespace(public_url="https://two.example.test", builtin=False)),
    )

    assert build.client_build_hash([]) == first_hash
    assert build.client_build_hash(["sign-tool"]) != first_hash


def test_release_version_is_used_for_version_info_and_minimal_manifest(tmp_path, monkeypatch):
    version = "9.8.7"
    monkeypatch.setattr(build, "release_version", version)
    version_path = tmp_path / "version_info.txt"
    exe_path = tmp_path / "MarathonWorker.exe"
    exe_path.write_bytes(b"exe")

    build.write_client_version_info(version_path)
    manifest = build.client_manifest(exe_path)
    package_dir = tmp_path / "package"
    monkeypatch.setattr(build, "client_package_dir", package_dir)
    build.publish_client(exe_path)

    version_info = version_path.read_text(encoding="utf-8")
    assert "filevers=(9, 8, 7, 0)" in version_info
    assert f"StringStruct('FileVersion', '{version}')" in version_info
    assert f"StringStruct('ProductVersion', '{version}')" in version_info
    assert manifest == {
        "version": version,
        "sha256": hashlib.sha256(exe_path.read_bytes()).hexdigest(),
    }
    assert json.loads((package_dir / "client.json").read_text(encoding="utf-8")) == manifest



def test_client_publishes_exe_when_runtime_backup_cannot_be_deleted(tmp_path, monkeypatch, capsys):
    paths = _patch_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(build, "load_server_config", lambda: _config())
    monkeypatch.setattr(build, "client_build_hash", lambda sign_command: "new-client-hash")
    exe_path = paths.client_build_dir / "dist" / "MarathonWorker.exe"
    exe_path.parent.mkdir(parents=True)
    exe_path.write_bytes(b"new executable")
    monkeypatch.setattr(build, "_build_client_exe", lambda sign_command, work_dir: exe_path)

    def fake_build_runtime(target):
        target.mkdir(parents=True)
        (target / "runtime.json").write_text('{"version":"new"}\n', encoding="utf-8")

    monkeypatch.setattr(build, "build_runtime", fake_build_runtime)
    old_runtime = paths.runtime_publish_dir
    old_runtime.mkdir(parents=True)
    (old_runtime / "runtime.json").write_text('{"version":"old"}\n', encoding="utf-8")
    original_remove = build._remove_runtime_path

    def block_old_runtime(path):
        if ".old-" in path.name:
            raise PermissionError("locked by scanner")
        return original_remove(path)

    monkeypatch.setattr(build, "_remove_runtime_path", block_old_runtime)
    monkeypatch.setattr(build, "_sleep", lambda delay: None, raising=False)

    build.build_client(strict=True)

    published_exe = paths.client_package_dir / "MarathonWorker.exe"
    assert published_exe.read_bytes() == b"new executable"
    assert json.loads((paths.client_package_dir / "client.json").read_text(encoding="utf-8")) == {
        "version": build.release_version,
        "sha256": hashlib.sha256(b"new executable").hexdigest(),
    }
    assert build.stamp_matches("client", "new-client-hash")
    assert not (paths.client_build_dir / "dist").exists()
    assert "ließ sich nicht löschen (locked by scanner)" in capsys.readouterr().out
