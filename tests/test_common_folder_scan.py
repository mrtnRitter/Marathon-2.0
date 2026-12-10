from __future__ import annotations

import os
from pathlib import Path
import stat
import threading
from types import SimpleNamespace

import pytest

import marathon.common.folder_scan as folder_scan
from marathon.common.folder_scan import FileStat, FolderUnavailable, ScanStopped, WatchSettings, iter_folder


def settings(path: Path, *, recursive: bool = True) -> WatchSettings:
    return WatchSettings(str(path), (".mxf",), (".tmp",), 0, recursive)


def test_iter_folder_filters_regular_files(tmp_path: Path) -> None:
    (tmp_path / "keep.MXF").write_bytes(b"abc")
    (tmp_path / "ignore.tmp").write_bytes(b"x")
    (tmp_path / "other.mov").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "nested.mxf").write_bytes(b"12345")

    found = dict(iter_folder(settings(tmp_path)))

    assert set(found) == {str(tmp_path / "keep.MXF"), str(tmp_path / "sub" / "nested.mxf")}
    assert found[str(tmp_path / "keep.MXF")].size == 3
    assert all(isinstance(value, FileStat) for value in found.values())


def test_iter_folder_non_recursive_skips_subfolders(tmp_path: Path) -> None:
    (tmp_path / "top.mxf").touch()
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "nested.mxf").touch()

    assert [path for path, _ in iter_folder(settings(tmp_path, recursive=False))] == [str(tmp_path / "top.mxf")]


def test_iter_folder_skips_symbolic_links(tmp_path: Path) -> None:
    target = tmp_path / "target.mxf"
    target.touch()
    link = tmp_path / "link.mxf"
    try:
        link.symlink_to(target)
    except (NotImplementedError, OSError) as error:
        pytest.skip(f"symlinks unavailable: {error}")

    assert [path for path, _ in iter_folder(settings(tmp_path))] == [str(target)]


@pytest.mark.parametrize(("platform", "expected_count"), [("posix", 1), ("nt", 0)])
def test_reparse_point_attribute_is_checked_only_on_windows(
    monkeypatch: pytest.MonkeyPatch, platform: str, expected_count: int
) -> None:
    class EntryStat:
        st_mode = stat.S_IFREG
        st_size = 1
        st_mtime_ns = 2
        st_file_attributes = 0x400

    class Entry:
        name = "link.mxf"
        path = "/watch/link.mxf"

        def is_symlink(self) -> bool:
            return False

        def stat(self, *, follow_symlinks: bool = False) -> EntryStat:
            return EntryStat()

    class Entries:
        def __enter__(self):
            return iter([Entry()])

        def __exit__(self, *_args):
            return False

    platform_os = SimpleNamespace(name=platform, scandir=lambda _path: Entries())
    monkeypatch.setattr(folder_scan, "os", platform_os)

    assert len(list(iter_folder(settings(Path("/watch"))))) == expected_count


def test_iter_folder_skips_unreadable_subfolder(tmp_path: Path) -> None:
    if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
        pytest.skip("permission bits are bypassed on this platform or as root")
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    (blocked / "hidden.mxf").touch()
    blocked.chmod(0)
    try:
        assert list(iter_folder(settings(tmp_path))) == []
    finally:
        blocked.chmod(0o700)


def test_iter_folder_missing_root_uses_existing_error_text(tmp_path: Path) -> None:
    missing = tmp_path / "missing"

    with pytest.raises(FolderUnavailable, match=f"Ordner nicht gefunden: {missing}"):
        list(iter_folder(settings(missing)))


def test_iter_folder_stops_promptly(tmp_path: Path) -> None:
    (tmp_path / "one.mxf").touch()
    stop = threading.Event()
    stop.set()

    with pytest.raises(ScanStopped):
        next(iter_folder(settings(tmp_path), stop))
