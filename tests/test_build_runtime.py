import json
import os
import stat
import sys
import zipfile
from pathlib import Path

import pytest

import build


def _prepare_runtime_repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    requirements = root / "requirements"
    requirements.mkdir()
    runtime_requirements = requirements / "runtime.txt"
    runtime_requirements.write_text("numpy==2.3.5\n", encoding="utf-8")
    tools = root / ".tools" / "python-embed"
    tools.mkdir(parents=True)
    runtime_source = root / "marathon"
    (runtime_source / "common").mkdir(parents=True)
    (runtime_source / "modules" / "transcode").mkdir(parents=True)
    (runtime_source / "worker").mkdir(parents=True)
    (runtime_source / "client").mkdir(parents=True)
    for relative, content in {
        "__init__.py": "",
        "common/__init__.py": "",
        "common/version.py": "version = 1\n",
        "modules/__init__.py": "",
        "modules/transcode/profile.json": "{}\n",
        "worker/__init__.py": "",
        "worker/module_host.py": "host = True\n",
        "worker/runtime.py": "bridge-only = True\n",
        "client/app.py": "bridge-only = True\n",
        "modules/__pycache__/stale.pyc": "cache",
        "common/stale.pyc": "cache",
    }.items():
        path = runtime_source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    major, minor, patch = sys.version_info[:3]
    version = f"{major}.{minor}.{patch}"
    version_tag = f"{major}{minor}"
    archive_path = tools / f"python-{version}-embed-amd64.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("python.exe", b"executable")
        archive.writestr(f"python{version_tag}.zip", b"stdlib")
        archive.writestr(f"python{version_tag}.dll", b"dll")

    target = root / ".build" / "client-tools" / "marathon-runtime"
    publish_dir = root / ".data" / "client-tools" / "marathon-runtime"
    for name, value in {
        "root_dir": root,
        "runtime_requirements_file": runtime_requirements,
        "runtime_embed_dir": tools,
        "runtime_publish_dir": publish_dir,
        "is_windows": True,
    }.items():
        monkeypatch.setattr(build, name, value)
    return root, target, publish_dir, archive_path, version_tag


def test_runtime_layout_and_manifest(tmp_path, monkeypatch):
    root, target, _, _, version_tag = _prepare_runtime_repo(tmp_path, monkeypatch)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        site_packages = Path(command[command.index("--target") + 1])
        (site_packages / "numpy").mkdir(parents=True)
        (site_packages / "numpy" / "__init__.py").write_text("numpy = True\n", encoding="utf-8")

    monkeypatch.setattr(build, "run", fake_run)
    monkeypatch.setattr(build, "release_version", "8.7.6")

    build.build_runtime(target)

    assert (target / "python" / "python.exe").read_bytes() == b"executable"
    assert (target / "python" / f"python{version_tag}.zip").read_bytes() == b"stdlib"
    assert (target / "python" / f"python{version_tag}._pth").read_text(encoding="utf-8") == (
        f"python{version_tag}.zip\n.\nLib/site-packages\n..\n"
    )
    assert (target / "python" / "Lib" / "site-packages" / "numpy" / "__init__.py").is_file()
    assert (target / "marathon" / "__init__.py").is_file()
    assert (target / "marathon" / "common" / "version.py").is_file()
    assert (target / "marathon" / "modules" / "transcode" / "profile.json").is_file()
    assert (target / "marathon" / "worker" / "module_host.py").is_file()
    assert not (target / "marathon" / "worker" / "runtime.py").exists()
    assert not (target / "marathon" / "client").exists()
    assert not list(target.rglob("*.pyc"))
    assert not list(target.rglob("__pycache__"))
    assert json.loads((target / "runtime.json").read_text(encoding="utf-8")) == {"version": "8.7.6"}
    assert commands[0][commands[0].index("--target") + 1].endswith("python/Lib/site-packages")
    assert commands[0][commands[0].index("--only-binary=:all:")] == "--only-binary=:all:"
    assert commands[0][commands[0].index("--platform") + 1] == "win_amd64"
    assert commands[0][commands[0].index("--python-version") + 1] == f"{sys.version_info.major}.{sys.version_info.minor}"
    assert commands[0][-2:] == ["-r", str(root / "requirements" / "runtime.txt")]


def test_publish_runtime_swaps_via_neighbor_directory(tmp_path, monkeypatch):
    _, _, target, _, _ = _prepare_runtime_repo(tmp_path, monkeypatch)
    source = tmp_path / "build" / "marathon-runtime"
    source.mkdir(parents=True)
    (source / "runtime.json").write_text('{"version":"new"}\n', encoding="utf-8")
    target.mkdir(parents=True)
    (target / "runtime.json").write_text('{"version":"old"}\n', encoding="utf-8")
    stale_neighbors = []
    for suffix in ("old-abandoned", "build-abandoned", "publish-abandoned", "foreign"):
        stale = target.parent / f".{target.name}.{suffix}"
        stale.mkdir()
        (stale / "incomplete.txt").write_text("stale", encoding="utf-8")
        stale_neighbors.append(stale)
    moves = []
    original_replace = os.replace

    def recording_replace(source_path, target_path):
        moves.append((Path(source_path), Path(target_path)))
        return original_replace(source_path, target_path)

    monkeypatch.setattr(build.os, "replace", recording_replace)

    build.publish_runtime(source)

    assert json.loads((target / "runtime.json").read_text(encoding="utf-8")) == {"version": "new"}
    assert any(destination == target and source_path.parent == target.parent for source_path, destination in moves)
    assert all(not stale.exists() for stale in stale_neighbors[:3])
    assert [path for path in target.parent.iterdir() if path != target] == [stale_neighbors[3]]
    assert (stale_neighbors[3] / "incomplete.txt").read_text(encoding="utf-8") == "stale"
    assert (source / "runtime.json").is_file()


def test_replace_runtime_keeps_new_target_when_backup_cannot_be_deleted(tmp_path, monkeypatch, capsys):
    root, _, target, _, _ = _prepare_runtime_repo(tmp_path, monkeypatch)
    target.mkdir(parents=True)
    (target / "version.txt").write_text("old", encoding="utf-8")
    source = tmp_path / "build" / "marathon-runtime"
    source.mkdir(parents=True)
    (source / "version.txt").write_text("new", encoding="utf-8")
    original_remove = build._remove_runtime_path
    blocked_paths = []

    def block_backup(path):
        if ".old-" in path.name:
            blocked_paths.append(path)
            raise PermissionError("locked by scanner")
        return original_remove(path)

    monkeypatch.setattr(build, "_remove_runtime_path", block_backup)
    monkeypatch.setattr(build, "_sleep", lambda delay: None, raising=False)

    build._replace_runtime_directory(source, target)

    assert (target / "version.txt").read_text(encoding="utf-8") == "new"
    assert len(blocked_paths) == 1
    assert blocked_paths[0].is_dir()
    assert f"  Hinweis: {blocked_paths[0].relative_to(root).as_posix()} ließ sich nicht löschen (locked by scanner); der nächste Build versucht es erneut." in capsys.readouterr().out


def test_remove_runtime_path_retries_and_clears_readonly_attribute(tmp_path, monkeypatch):
    target = tmp_path / "runtime"
    target.mkdir()
    child = target / "readonly.txt"
    child.write_text("data", encoding="utf-8")
    original_unlink = build.os.unlink
    unlink_calls = 0
    chmod_calls = []
    sleep_calls = []

    def flaky_unlink(path, *args, **kwargs):
        nonlocal unlink_calls
        unlink_calls += 1
        if unlink_calls <= 4:
            raise PermissionError("temporary lock")
        return original_unlink(path, *args, **kwargs)

    def recording_chmod(path, mode, *args, **kwargs):
        chmod_calls.append((Path(path), mode))

    monkeypatch.setattr(build.os, "unlink", flaky_unlink)
    monkeypatch.setattr(build.os, "chmod", recording_chmod)
    monkeypatch.setattr(build, "_sleep", sleep_calls.append, raising=False)

    build._remove_runtime_path(target)

    assert not target.exists()
    assert sleep_calls == [0.1, 0.2]
    assert unlink_calls >= 5
    assert (child, stat.S_IWRITE) in chmod_calls


def test_runtime_archive_download_interruption_leaves_no_partial_cache(tmp_path, monkeypatch):
    cache_dir = tmp_path / ".tools" / "python-embed"
    target = cache_dir / "python-3.13.0-embed-amd64.zip"
    cache_dir.mkdir(parents=True)

    class InterruptedResponse:
        def __init__(self):
            self.read_count = 0

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, size=-1):
            self.read_count += 1
            if self.read_count == 1:
                return b"partial archive"
            raise OSError("connection interrupted")

    monkeypatch.setattr(build.urllib.request, "urlopen", lambda url, timeout: InterruptedResponse())

    with pytest.raises(build.BuildError, match="Download fehlgeschlagen"):
        build.download("https://www.python.org/archive.zip", target)

    assert not target.exists()
    assert list(cache_dir.iterdir()) == []
