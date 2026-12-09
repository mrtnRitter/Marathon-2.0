import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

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
    monkeypatch.setattr(build, "prod_client_build_dir", build_dir / "prod-client", raising=False)
    monkeypatch.setattr(build, "update_build_dir", update_dir, raising=False)
    monkeypatch.setattr(build, "static_dir", static_dir)
    monkeypatch.setattr(build, "signing_key_file", root / ".data" / "signing" / "package_ed25519.pem", raising=False)
    monkeypatch.setattr(build, "package_out_dir", root / ".data" / "packages" / "out", raising=False)
    monkeypatch.setattr(build, "requirements_file", requirement_files[0])
    monkeypatch.setattr(build, "client_requirements_file", requirement_files[1])
    monkeypatch.setattr(build, "client_build_requirements_file", requirement_files[2])
    client_package_dir = root / ".data" / "client"
    runtime_publish_dir = root / ".data" / "client-tools" / "marathon-runtime"
    caddy_root_cert = root / ".cert" / "caddy" / "pki" / "authorities" / "local" / "root.crt"
    monkeypatch.setattr(build, "client_package_dir", client_package_dir)
    monkeypatch.setattr(build, "runtime_publish_dir", runtime_publish_dir)
    monkeypatch.setattr(build, "caddy_root_cert", caddy_root_cert)
    return SimpleNamespace(
        root=root,
        build_dir=build_dir,
        update_dir=update_dir,
        static_dir=static_dir,
        requirement_files=requirement_files,
        client_package_dir=client_package_dir,
        runtime_publish_dir=runtime_publish_dir,
        caddy_root_cert=caddy_root_cert,
    )


def _prod_config(*, public_url="", root_ca_file="", role="dev", sign_command=()):
    return SimpleNamespace(
        instance=SimpleNamespace(role=role),
        prod_client=SimpleNamespace(public_url=public_url, root_ca_file=root_ca_file),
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
    monkeypatch.setattr(build, "load_server_config", lambda: _prod_config())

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
    monkeypatch.setattr(build, "load_server_config", lambda: _prod_config())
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
    monkeypatch.setattr(build, "load_server_config", lambda: calls.append("load_server_config") or SimpleNamespace())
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
        "load_server_config",
        *( [("build_client", True)] if windows else [] ),
    ]
    if not windows:
        assert "  Kein passender Worker-Client im Update-Paket, vorhandener bleibt" in capsys.readouterr().out


def test_update_finish_without_runtime_keeps_installed_runtime(update_paths, monkeypatch, capsys):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir(parents=True)
    runtime_dir = paths.runtime_publish_dir
    runtime_dir.mkdir(parents=True)
    runtime_manifest = runtime_dir / "runtime.json"
    runtime_manifest.write_text('{"version":"1.2.3"}\n', encoding="utf-8")
    _write_client_package(paths, root_ca_pem="")
    _prepare_update_finish(monkeypatch, paths, windows=False, builtin=False)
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
    cert_path = paths.root / "root.crt"
    root_ca_pem = _test_root_certificate()
    cert_path.write_text(root_ca_pem, encoding="utf-8")
    monkeypatch.setattr(
        build, "load_server_config",
        lambda: _prod_config(public_url="https://prod.example.test", root_ca_file="root.crt"),
    )
    monkeypatch.setattr(build, "is_windows", True)
    commands, _ = _mock_git_and_run(monkeypatch, paths)
    monkeypatch.setattr(build, "check_python", lambda: None)

    def fake_build_prod_client(config, pem, target_dir):
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "MarathonWorker.exe").write_bytes(b"worker client")
        (target_dir / "client.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(build, "build_prod_client", fake_build_prod_client)
    monkeypatch.setattr(build, "build_runtime", lambda *_: pytest.fail("runtime build must be skipped"))
    monkeypatch.setattr(sys, "argv", ["build.py", "--update-package", "--no-runtime"])

    assert build.main() == 0

    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    assert "--client" in package_command
    assert "--client-tools" not in package_command
    assert "  Hinweis: Keine Laufzeit im Paket (--no-runtime)" in capsys.readouterr().out


def _test_root_certificate() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Marathon test root")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _write_client_package(paths, *, server_url="https://prod.example.test", root_ca_pem="", manifest=None):
    client_dir = paths.root / "client"
    client_dir.mkdir(parents=True, exist_ok=True)
    exe_path = client_dir / "MarathonWorker.exe"
    exe_bytes = b"packaged worker executable"
    exe_path.write_bytes(exe_bytes)
    package_manifest = {
        "version": "2.0.0",
        "sha256": hashlib.sha256(exe_bytes).hexdigest(),
        "server_url": server_url,
        "root_ca_sha256": build.root_ca_sha256(root_ca_pem),
    }
    if manifest is not None:
        package_manifest.update(manifest)
    (client_dir / "client.json").write_text(json.dumps(package_manifest), encoding="utf-8")
    return client_dir, package_manifest


def _prepare_update_finish(monkeypatch, paths, *, windows, public_url="https://prod.example.test", builtin=True):
    calls = []
    config = SimpleNamespace(proxy=SimpleNamespace(public_url=public_url, builtin=builtin))
    monkeypatch.setattr(build, "is_windows", windows)
    monkeypatch.setattr(build, "venv_python", lambda: paths.root / ".venv" / "bin" / "python")
    monkeypatch.setattr(build, "setup_venv", lambda: calls.append("setup_venv"))
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    monkeypatch.setattr(build, "load_server_config", lambda: calls.append("load_server_config") or config)
    monkeypatch.setattr(build, "client_proxy_settings", lambda value: (public_url, builtin))
    monkeypatch.setattr(
        build, "build_client",
        lambda *, strict=False, include_runtime=True: calls.append(
            ("build_client", strict) if include_runtime else ("build_client", strict, include_runtime)
        ),
    )
    monkeypatch.delenv("PIP_NO_INDEX", raising=False)
    monkeypatch.delenv("PIP_FIND_LINKS", raising=False)
    return calls, config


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
    _write_client_package(paths, root_ca_pem="")
    calls, _ = _prepare_update_finish(monkeypatch, paths, windows=False, builtin=False)
    published = []
    monkeypatch.setattr(build, "publish_runtime", lambda source: published.append(Path(source)))

    build.update_finish(wheels_dir)

    assert published == [runtime_dir]
    assert calls == [
        "setup_venv",
        ([str(paths.root / ".venv" / "bin" / "python"), "-m", "marathon.server.db", "upgrade"], {}),
        "load_server_config",
    ]


@pytest.mark.parametrize("windows", [False, True])
def test_update_finish_installs_matching_packaged_client_without_rebuilding(
    update_paths, monkeypatch, capsys, windows,
):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    root_ca_pem = _test_root_certificate()
    paths.caddy_root_cert.parent.mkdir(parents=True)
    paths.caddy_root_cert.write_text(root_ca_pem, encoding="utf-8")
    client_dir, manifest = _write_client_package(
        paths, server_url="HTTPS://PROD.EXAMPLE.TEST/", root_ca_pem=root_ca_pem,
    )
    calls, _ = _prepare_update_finish(monkeypatch, paths, windows=windows)

    build.update_finish(wheels_dir)

    assert calls == [
        "setup_venv",
        ([str(paths.root / ".venv" / "bin" / "python"), "-m", "marathon.server.db", "upgrade"], {}),
        "load_server_config",
    ]
    assert (paths.client_package_dir / "MarathonWorker.exe").read_bytes() == (client_dir / "MarathonWorker.exe").read_bytes()
    assert json.loads((paths.client_package_dir / "client.json").read_text(encoding="utf-8")) == manifest
    assert capsys.readouterr().out == (
        "  Hinweis: Keine Laufzeit im Paket; Worker-Clients erhalten sie mit dem nächsten Update\n"
        "  Worker-Client 2.0.0 aus dem Update-Paket übernommen\n"
    )


@pytest.mark.parametrize("windows", [False, True])
def test_update_finish_rejects_wrong_server_and_keeps_existing_client(
    update_paths, monkeypatch, capsys, windows,
):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    _write_client_package(paths, server_url="https://another.example.test")
    runtime_manifest = paths.runtime_publish_dir / "runtime.json"
    runtime_manifest.parent.mkdir(parents=True)
    runtime_manifest.write_text('{"version":"1.2.3"}\n', encoding="utf-8")
    paths.client_package_dir.mkdir(parents=True)
    installed_exe = paths.client_package_dir / "MarathonWorker.exe"
    installed_manifest = paths.client_package_dir / "client.json"
    installed_exe.write_bytes(b"existing executable")
    installed_manifest.write_text('{"existing": true}', encoding="utf-8")
    calls, _ = _prepare_update_finish(monkeypatch, paths, windows=windows, builtin=False)

    def record_client_build(*, strict=False, include_runtime=True):
        calls.append(("build_client", strict) if include_runtime else ("build_client", strict, include_runtime))
        if include_runtime:
            runtime_manifest.write_text('{"version":"rebuilt"}\n', encoding="utf-8")

    monkeypatch.setattr(build, "build_client", record_client_build)
    build.update_finish(wheels_dir)

    assert runtime_manifest.read_text(encoding="utf-8") == '{"version":"1.2.3"}\n'
    assert installed_exe.read_bytes() == b"existing executable"
    assert installed_manifest.read_text(encoding="utf-8") == '{"existing": true}'
    if windows:
        assert ("build_client", True, False) in calls
    else:
        assert not any(isinstance(call, tuple) and call[0] == "build_client" for call in calls)
    output = capsys.readouterr().out
    assert "  Hinweis: Worker-Client im Paket ist für https://another.example.test, dieser Server ist https://prod.example.test – nicht übernommen" in output
    if not windows:
        assert "  Kein passender Worker-Client im Update-Paket, vorhandener bleibt" in output


@pytest.mark.parametrize(
    ("server_cert", "expected_hint"),
    [
        (None, "  Hinweis: Stammzertifikat dieses Servers fehlt – Worker-Client nicht übernommen"),
        ("different", "  Hinweis: Worker-Client im Paket hat ein anderes Stammzertifikat als dieser Server – nicht übernommen"),
        ("invalid", "  Hinweis: Worker-Client im Paket hat ein anderes Stammzertifikat als dieser Server – nicht übernommen"),
    ],
)
def test_update_finish_rejects_missing_or_different_server_certificate(
    update_paths, monkeypatch, capsys, server_cert, expected_hint,
):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    package_cert = _test_root_certificate()
    _write_client_package(paths, root_ca_pem=package_cert)
    if server_cert is not None:
        paths.caddy_root_cert.parent.mkdir(parents=True)
        value = _test_root_certificate() if server_cert == "different" else "not a PEM certificate"
        paths.caddy_root_cert.write_text(value, encoding="utf-8")
    calls, _ = _prepare_update_finish(monkeypatch, paths, windows=False, builtin=True)

    build.update_finish(wheels_dir)

    assert not paths.client_package_dir.exists()
    assert not any(isinstance(call, tuple) and call[0] == "build_client" for call in calls)
    output = capsys.readouterr().out
    assert expected_hint in output
    assert "  Kein passender Worker-Client im Update-Paket, vorhandener bleibt" in output


def test_update_finish_external_proxy_ignores_packaged_root_certificate_hash(update_paths, monkeypatch):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    client_dir, manifest = _write_client_package(paths, manifest={"root_ca_sha256": "not-a-certificate-hash"})
    _prepare_update_finish(monkeypatch, paths, windows=False, builtin=False)

    assert build.install_packaged_client(client_dir, SimpleNamespace()) is True
    assert json.loads((paths.client_package_dir / "client.json").read_text(encoding="utf-8")) == manifest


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
        manifest["root_ca_sha256"] = None
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    else:
        (client_dir / "MarathonWorker.exe").unlink()

    with pytest.raises(build.BuildError, match="Worker-Client im Update-Paket ist beschädigt"):
        build.install_packaged_client(client_dir, SimpleNamespace())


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
        build.install_packaged_client(client_dir, SimpleNamespace())


def test_install_packaged_client_cleans_temp_files_if_manifest_replace_fails(update_paths, monkeypatch):
    paths = update_paths
    client_dir, _ = _write_client_package(paths, root_ca_pem="")
    monkeypatch.setattr(build, "client_proxy_settings", lambda config: ("https://prod.example.test", False))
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
        build.install_packaged_client(client_dir, SimpleNamespace())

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
    _prepare_update_finish(monkeypatch, paths, windows=False, builtin=False)
    monkeypatch.setattr(build, "check_python", lambda: None)
    monkeypatch.setattr(sys, "argv", ["build.py", "--update-finish", "--wheels", str(wheels_dir)])

    assert build.main() == 1
    assert "Fehler: Worker-Client im Update-Paket ist beschädigt" in capsys.readouterr().err


def test_update_finish_wraps_server_config_error(update_paths, monkeypatch):
    paths = update_paths
    wheels_dir = paths.root / "wheels"
    wheels_dir.mkdir()
    monkeypatch.setattr(build, "setup_venv", lambda: None)
    monkeypatch.setattr(build, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(build, "load_server_config", lambda: (_ for _ in ()).throw(build.ConfigError("invalid config")))

    with pytest.raises(build.BuildError, match="invalid config"):
        build.update_finish(wheels_dir)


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


def test_update_package_rejects_prod_client_before_ui_on_non_windows(update_paths, monkeypatch):
    paths = update_paths
    monkeypatch.setattr(
        build,
        "load_server_config",
        lambda: _prod_config(public_url="https://prod.example.test", root_ca_file="root.crt"),
    )
    monkeypatch.setattr(build, "is_windows", False)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if command[:3] == ["git", "rev-parse", "HEAD"]:
            return SimpleNamespace(stdout=f"{COMMIT}\n")
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(build, "run", fake_run)
    monkeypatch.setattr(build, "build_ui", lambda: pytest.fail("UI must not build"))
    monkeypatch.setattr(build, "download_wheels", lambda *args: pytest.fail("Wheels must not download"))

    with pytest.raises(build.BuildError) as error:
        build.update_package()
    assert str(error.value) == (
        "Worker-Client für Prod lässt sich nur unter Windows bauen – "
        "[prod_client] public_url leeren oder unter Windows bauen"
    )

    assert commands[-1] == ["git", "rev-parse", "HEAD"]


@pytest.mark.parametrize(
    ("root_ca_file", "contents", "expected"),
    [
        ("missing.crt", None, "Stammzertifikat für Prod fehlt:"),
        ("invalid.crt", "not a certificate", "Stammzertifikat für Prod ist ungültig:"),
    ],
)
def test_update_package_rejects_missing_or_invalid_prod_certificate_before_ui(
    update_paths, monkeypatch, root_ca_file, contents, expected
):
    paths = update_paths
    cert_path = paths.root / root_ca_file
    if contents is not None:
        cert_path.write_text(contents, encoding="utf-8")
    monkeypatch.setattr(
        build,
        "load_server_config",
        lambda: _prod_config(public_url="https://prod.example.test", root_ca_file=root_ca_file),
    )
    monkeypatch.setattr(build, "is_windows", True)
    monkeypatch.setattr(
        build,
        "run",
        lambda command, **kwargs: SimpleNamespace(stdout=f"{COMMIT}\n" if command[:3] == ["git", "rev-parse", "HEAD"] else ""),
    )
    monkeypatch.setattr(build, "build_ui", lambda: pytest.fail("UI must not build"))
    monkeypatch.setattr(build, "download_wheels", lambda *args: pytest.fail("Wheels must not download"))

    with pytest.raises(build.BuildError, match=expected):
        build.update_package()


def test_update_package_rejects_empty_prod_certificate_before_ui(update_paths, monkeypatch):
    paths = update_paths
    cert_path = paths.root / "empty.crt"
    cert_path.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        build,
        "load_server_config",
        lambda: _prod_config(public_url="https://prod.example.test", root_ca_file="empty.crt"),
    )
    monkeypatch.setattr(build, "is_windows", True)
    _mock_git_and_run(monkeypatch, paths)
    monkeypatch.setattr(build, "build_ui", lambda: pytest.fail("UI must not build"))

    with pytest.raises(build.BuildError) as error:
        build.update_package()

    assert str(error.value) == f"Stammzertifikat für Prod ist ungültig: {cert_path}"


def test_update_package_builds_prod_client_and_passes_it_to_packager(update_paths, monkeypatch, capsys):
    paths = update_paths
    cert_path = paths.root / "root.crt"
    root_ca_pem = _test_root_certificate()
    cert_path.write_text(root_ca_pem, encoding="utf-8")
    monkeypatch.setattr(
        build,
        "load_server_config",
        lambda: _prod_config(public_url="https://prod.example.test", root_ca_file="root.crt"),
    )
    monkeypatch.setattr(build, "is_windows", True)
    client_cache = paths.root / ".data" / "client"
    client_cache.mkdir(parents=True)
    (client_cache / "MarathonWorker.exe").write_bytes(b"existing client")
    (client_cache / "client.json").write_text("existing manifest", encoding="utf-8")
    commands, calls = _mock_git_and_run(monkeypatch, paths)
    runtime_builds = []

    def fake_build_runtime(target):
        target = Path(target)
        target.mkdir(parents=True, exist_ok=True)
        (target / "runtime.json").write_text(json.dumps({"version": build.release_version}), encoding="utf-8")
        runtime_builds.append(target)

    monkeypatch.setattr(build, "build_runtime", fake_build_runtime)

    expected_root_ca_pem = root_ca_pem

    def fake_build_exe(server_url, root_ca_pem, sign_command, work_dir):
        assert server_url == "https://prod.example.test"
        assert root_ca_pem == expected_root_ca_pem
        assert work_dir == paths.build_dir / "prod-client"
        work_dir.mkdir(parents=True, exist_ok=True)
        exe = work_dir / "MarathonWorker.exe"
        exe.write_bytes(b"prod executable")
        return exe

    monkeypatch.setattr(build, "_build_client_exe", fake_build_exe)
    build.update_package()

    client_dir = paths.update_dir / "client"
    assert (client_dir / "MarathonWorker.exe").read_bytes() == b"prod executable"
    assert (client_dir / "client.json").exists()
    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    client_tools_dir = paths.update_dir / "client-tools"
    assert package_command[-4:] == ["--client", str(client_dir), "--client-tools", str(client_tools_dir)]
    assert runtime_builds == [client_tools_dir / "marathon-runtime"]
    assert (client_tools_dir / "marathon-runtime" / "runtime.json").is_file()
    assert calls.count("build_ui") == 1
    assert "Worker-Client für https://prod.example.test im Paket" in capsys.readouterr().out
    assert (client_cache / "MarathonWorker.exe").read_bytes() == b"existing client"
    assert (client_cache / "client.json").read_text(encoding="utf-8") == "existing manifest"


def test_update_package_without_prod_url_prints_hint_and_omits_client_option(update_paths, monkeypatch, capsys):
    paths = update_paths
    commands, _ = _mock_git_and_run(monkeypatch, paths)
    monkeypatch.setattr(build, "load_server_config", lambda: _prod_config())

    build.update_package()

    package_command = next(command for command, _ in commands if "marathon.packaging" in command and "build" in command)
    assert "--client" not in package_command
    assert "Hinweis: Kein Worker-Client im Paket ([prod_client] public_url leer)" in capsys.readouterr().out
