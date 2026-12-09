import hashlib
import threading
from pathlib import Path

import pytest

from marathon.client.tools import ToolError, ToolStore


def make_manifest(name: str, version: str, files: dict[str, bytes]) -> dict:
    return {
        "name": name,
        "version": version,
        "files": [
            {"path": path, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            for path, content in files.items()
        ],
    }


def make_store(base: Path, manifest: list[dict], contents: dict[tuple[str, str], bytes], downloaded=None):
    def download(name: str, relative_path: str, target: Path, stop: threading.Event) -> None:
        if downloaded is not None:
            downloaded.append((name, relative_path))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents[(name, relative_path)])

    return ToolStore(base, lambda: manifest, download)


def test_first_version_is_active_immediately(tmp_path: Path) -> None:
    files = {"bin/ffmpeg": b"ffmpeg bytes", "README.txt": b"tool docs"}
    manifest = [make_manifest("ffmpeg", "0123456789abcdef", files)]
    store = make_store(tmp_path, manifest, {("ffmpeg", path): data for path, data in files.items()})

    result = store.sync(threading.Event())

    version_dir = tmp_path / "tools" / "ffmpeg" / "0123456789abcdef"
    assert result.updated == ["ffmpeg"]
    assert result.failed == {}
    assert (version_dir / "bin/ffmpeg").read_bytes() == b"ffmpeg bytes"
    assert (version_dir / "README.txt").read_bytes() == b"tool docs"
    assert (tmp_path / "tools" / "ffmpeg" / "current.txt").read_text() == "0123456789abcdef"
    assert store.tool_path("ffmpeg") == version_dir


def test_second_sync_skips_matching_tool(tmp_path: Path) -> None:
    files = {"bin/ffmpeg": b"ffmpeg bytes"}
    manifest = [make_manifest("ffmpeg", "0123456789abcdef", files)]
    downloaded = []
    store = make_store(tmp_path, manifest, {("ffmpeg", path): data for path, data in files.items()}, downloaded)

    store.sync(threading.Event())
    downloaded.clear()
    result = store.sync(threading.Event())

    assert result.updated == []
    assert result.failed == {}
    assert downloaded == []


def test_same_size_corruption_is_reverified_and_repaired(tmp_path: Path) -> None:
    files = {"bin/ffmpeg": b"verified"}
    manifest = [make_manifest("ffmpeg", "0123456789abcdef", files)]
    downloaded = []
    store = make_store(tmp_path, manifest, {("ffmpeg", path): data for path, data in files.items()}, downloaded)
    store.sync(threading.Event())
    target = tmp_path / "tools" / "ffmpeg" / "0123456789abcdef" / "bin/ffmpeg"
    target.write_bytes(b"tampered")
    downloaded.clear()

    result = store.sync(threading.Event())

    assert result.updated == ["ffmpeg"]
    assert result.failed == {}
    assert downloaded == [("ffmpeg", "bin/ffmpeg")]
    assert target.read_bytes() == b"tampered"
    assert store.pending() == frozenset({"ffmpeg"})
    assert store.activate_pending() == frozenset({"ffmpeg"})
    assert (store.tool_path("ffmpeg") / "bin/ffmpeg").read_bytes() == b"verified"


def test_sync_stages_new_version_without_activation(tmp_path: Path) -> None:
    store = make_store(tmp_path, [], {})
    old_files = {"ffmpeg": b"old"}
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "0123456789abcdef", old_files)]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"old"))
    store.sync(threading.Event())

    new_files = {"ffmpeg": b"new"}
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", new_files)]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    result = store.sync(threading.Event())

    tool_dir = tmp_path / "tools" / "ffmpeg"
    assert result.updated == ["ffmpeg"]
    assert (tool_dir / "current.txt").read_text() == "0123456789abcdef"
    assert (tool_dir / "fedcba9876543210" / "ffmpeg").read_bytes() == b"new"
    assert store.pending() == frozenset({"ffmpeg"})
    assert store.tool_path("ffmpeg") == tool_dir / "0123456789abcdef"



def test_activate_pending_switches_and_removes_old_version(tmp_path: Path) -> None:
    old_files = {"ffmpeg": b"old"}
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", old_files)], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"new"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())

    assert store.activate_pending() == frozenset({"ffmpeg"})
    tool_dir = tmp_path / "tools" / "ffmpeg"
    assert (tool_dir / "current.txt").read_text() == "fedcba9876543210"
    assert store.tool_path("ffmpeg") == tool_dir / "fedcba9876543210"
    assert not (tool_dir / "0123456789abcdef").exists()
    assert store.pending() == frozenset()


def test_failed_old_version_removal_keeps_new_active_and_retries(tmp_path: Path, monkeypatch) -> None:
    import marathon.client.tools as client_tools

    old_files = {"ffmpeg": b"old"}
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", old_files)], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"new"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())

    old_dir = tmp_path / "tools" / "ffmpeg" / "0123456789abcdef"
    original_rmtree = client_tools.shutil.rmtree
    fail_removal = True

    def rmtree(path, *args, **kwargs):
        if Path(path) == old_dir and fail_removal:
            raise PermissionError("file is locked")
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(client_tools.shutil, "rmtree", rmtree)
    assert store.activate_pending() == frozenset({"ffmpeg"})
    assert store.tool_path("ffmpeg").name == "fedcba9876543210"
    assert old_dir.exists()

    fail_removal = False
    assert store.activate_pending() == frozenset()
    assert not old_dir.exists()


def test_pointer_change_error_stays_pending_and_retries(tmp_path: Path, monkeypatch) -> None:
    import marathon.client.tools as client_tools

    old_version = "0123456789abcdef"
    new_version = "fedcba9876543210"
    store = make_store(
        tmp_path,
        [make_manifest("ffmpeg", old_version, {"ffmpeg": b"old"})],
        {("ffmpeg", "ffmpeg"): b"old"},
    )
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", new_version, {"ffmpeg": b"new"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())

    original_replace = client_tools.os.replace
    current_file = tmp_path / "tools" / "ffmpeg" / "current.txt"

    def replace_then_fail_pointer(source, destination):
        result = original_replace(source, destination)
        if Path(destination) == current_file:
            raise OSError("pointer committed but acknowledgement failed")
        return result

    monkeypatch.setattr(client_tools.os, "replace", replace_then_fail_pointer)
    assert store.activate_pending() == frozenset()
    assert store.pending() == frozenset({"ffmpeg"})
    assert store.tool_path("ffmpeg").name == new_version

    monkeypatch.setattr(client_tools.os, "replace", original_replace)
    assert store.activate_pending() == frozenset({"ffmpeg"})
    assert store.pending() == frozenset()
    assert not (tmp_path / "tools" / "ffmpeg" / old_version).exists()


def test_pending_survives_restart(tmp_path: Path) -> None:
    old_files = {"ffmpeg": b"old"}
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", old_files)], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    new_files = {"ffmpeg": b"new"}
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", new_files)]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())

    restarted = make_store(tmp_path, [], {})
    assert restarted.pending() == frozenset({"ffmpeg"})
    assert restarted.activate_pending() == frozenset({"ffmpeg"})
    assert restarted.pending() == frozenset()


def test_tool_path_returns_only_active_versions(tmp_path: Path) -> None:
    old_files = {"ffmpeg": b"old"}
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", old_files)], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"new"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())

    assert store.tool_path("ffmpeg").name == "0123456789abcdef"
    assert store.pending() == frozenset({"ffmpeg"})
    with pytest.raises(ToolError):
        store.tool_path("not-installed")

def test_bad_checksum_keeps_old_version_and_removes_part(tmp_path: Path) -> None:
    old_files = {"ffmpeg": b"old"}
    first_manifest = [make_manifest("ffmpeg", "0123456789abcdef", old_files)]
    store = make_store(tmp_path, first_manifest, {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"expected"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"wrong"))

    result = store.sync(threading.Event())

    tool_dir = tmp_path / "tools" / "ffmpeg"
    assert result.failed == {"ffmpeg": "Zusatzprogramm ffmpeg: Prüfsumme stimmt nicht (ffmpeg)"}
    assert (tool_dir / "current.txt").read_text() == "0123456789abcdef"
    assert (tool_dir / "0123456789abcdef" / "ffmpeg").read_bytes() == b"old"
    assert not list(tool_dir.rglob("*.part"))


@pytest.mark.parametrize("path", ["../x", "a\\b", "/abs"])
def test_unsafe_paths_fail_per_tool(tmp_path: Path, path: str) -> None:
    manifest = [{"name": "ffmpeg", "version": "0123456789abcdef", "files": [{"path": path, "size": 1, "sha256": "0" * 64}]}]
    store = make_store(tmp_path, manifest, {})

    result = store.sync(threading.Event())

    assert "ffmpeg" in result.failed
    assert not (tmp_path / "tools" / "ffmpeg" / "current.txt").exists()


def test_removed_tool_is_deferred_until_activation(tmp_path: Path) -> None:
    files = {"ffmpeg": b"old"}
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", files)], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: []

    result = store.sync(threading.Event())
    tool_dir = tmp_path / "tools" / "ffmpeg"

    assert result.failed == {}
    assert tool_dir.exists()
    assert store.pending() == frozenset({"ffmpeg"})
    assert store.activate_pending() == frozenset({"ffmpeg"})
    assert not tool_dir.exists()


@pytest.mark.parametrize("crash_point", ["temp-write", "pointer-replace", "pending-remove", "old-remove"])
def test_restart_keeps_existing_active_directory_after_activation_crash(tmp_path: Path, monkeypatch, crash_point: str) -> None:
    import marathon.client.tools as client_tools

    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", {"ffmpeg": b"old"})], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"new"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())
    tool_dir = tmp_path / "tools" / "ffmpeg"
    old_dir = tool_dir / "0123456789abcdef"
    pending_file = tool_dir / "pending.json"

    class PowerLoss(BaseException):
        pass

    def crash(*_args, **_kwargs):
        raise PowerLoss()

    if crash_point == "temp-write":
        original_write_text = Path.write_text

        def write_then_crash(path, *args, **kwargs):
            result = original_write_text(path, *args, **kwargs)
            if path == tool_dir / "current.txt.tmp":
                crash()
            return result

        monkeypatch.setattr(Path, "write_text", write_then_crash)
    elif crash_point == "pointer-replace":
        original_replace = client_tools.os.replace

        def replace_then_crash(source, destination):
            result = original_replace(source, destination)
            if Path(destination) == tool_dir / "current.txt":
                crash()
            return result

        monkeypatch.setattr(client_tools.os, "replace", replace_then_crash)
    elif crash_point == "pending-remove":
        original_unlink = Path.unlink

        def unlink_then_crash(path, *args, **kwargs):
            result = original_unlink(path, *args, **kwargs)
            if path == pending_file:
                crash()
            return result

        monkeypatch.setattr(Path, "unlink", unlink_then_crash)
    else:
        original_rmtree = client_tools.shutil.rmtree

        def remove_then_crash(path, *args, **kwargs):
            result = original_rmtree(path, *args, **kwargs)
            if Path(path) == old_dir:
                crash()
            return result

        monkeypatch.setattr(client_tools.shutil, "rmtree", remove_then_crash)

    with pytest.raises(PowerLoss):
        store.activate_pending()

    restarted = make_store(tmp_path, [], {})
    active = restarted.tool_path("ffmpeg")
    assert active.is_dir()
    assert (active / "ffmpeg").read_bytes() in {b"old", b"new"}


def test_startup_recovers_dangling_current_from_pending(tmp_path: Path) -> None:
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", {"ffmpeg": b"old"})], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    store.fetch_manifest = lambda: [make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"new"})]
    store.download = lambda name, path, target, stop: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(b"new"))
    store.sync(threading.Event())

    tool_dir = tmp_path / "tools" / "ffmpeg"
    (tool_dir / "0123456789abcdef").rename(tool_dir / ".backup-0123456789abcdef")
    restarted = make_store(tmp_path, [], {})

    active = restarted.tool_path("ffmpeg")
    assert active.is_dir()
    assert (active / "ffmpeg").read_bytes() == b"new"


def test_startup_recovers_dangling_current_from_backup(tmp_path: Path) -> None:
    store = make_store(tmp_path, [make_manifest("ffmpeg", "0123456789abcdef", {"ffmpeg": b"old"})], {("ffmpeg", "ffmpeg"): b"old"})
    store.sync(threading.Event())
    tool_dir = tmp_path / "tools" / "ffmpeg"
    (tool_dir / "0123456789abcdef").rename(tool_dir / ".backup-0123456789abcdef")
    (tool_dir / "pending.json").unlink(missing_ok=True)

    restarted = make_store(tmp_path, [], {})

    active = restarted.tool_path("ffmpeg")
    assert active == tool_dir / ".backup-0123456789abcdef"
    assert (active / "ffmpeg").read_bytes() == b"old"


def test_manifest_failure_is_reported(tmp_path: Path) -> None:
    def fail():
        raise OSError("offline")

    store = ToolStore(tmp_path, fail, lambda *_: None)

    result = store.sync(threading.Event())

    assert result == store_result([], {"*": "Liste der Zusatzprogramme nicht abrufbar: offline"})


def store_result(updated: list[str], failed: dict[str, str]):
    from marathon.client.tools import SyncResult

    return SyncResult(updated, failed)


def test_stop_before_file_does_not_switch_current(tmp_path: Path) -> None:
    files = {"ffmpeg": b"new"}
    old_tool = tmp_path / "tools" / "ffmpeg"
    old_tool.mkdir(parents=True)
    (old_tool / "current.txt").write_text("0123456789abcdef")
    manifest = [make_manifest("ffmpeg", "fedcba9876543210", files)]
    store = make_store(tmp_path, manifest, {("ffmpeg", "ffmpeg"): b"new"})
    stop = threading.Event()
    stop.set()

    result = store.sync(stop)

    assert result == store_result([], {})
    assert (old_tool / "current.txt").read_text() == "0123456789abcdef"
    assert not (old_tool / "fedcba9876543210").exists()


def test_download_exception_does_not_block_other_tools(tmp_path: Path) -> None:
    manifests = [
        make_manifest("broken", "0123456789abcdef", {"x": b"x"}),
        make_manifest("ffmpeg", "fedcba9876543210", {"ffmpeg": b"ok"}),
    ]

    def download(name: str, relative_path: str, target: Path, stop: threading.Event) -> None:
        if name == "broken":
            raise OSError("download failed")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"ok")

    result = ToolStore(tmp_path, lambda: manifests, download).sync(threading.Event())

    assert result.updated == ["ffmpeg"]
    assert result.failed == {"broken": "download failed"}
    assert not list((tmp_path / "tools" / "broken").rglob("*.part"))


def test_missing_tool_path_raises_tool_error(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match="Zusatzprogramm fehlt: ffmpeg"):
        ToolStore(tmp_path, lambda: [], lambda *_: None).tool_path("ffmpeg")
