"""Regression tests for renaming the worker runtime during replacement."""

# IMPORTS
import os
from pathlib import Path

import pytest

import build


# FUNC
@pytest.fixture
def _runtime_dirs(tmp_path: Path) -> tuple[Path, Path]:
    source, target = tmp_path / "incoming", tmp_path / "runtime"
    for path, version in ((source, "new"), (target, "old")):
        path.mkdir()
        (path / "version.txt").write_text(version, encoding="utf-8")
    return source, target


def _fail_replace(
    monkeypatch: pytest.MonkeyPatch, pair: tuple[Path, Path], failures: list[BaseException]
) -> tuple[list[tuple[Path, Path]], list[float]]:
    real_replace = build.os.replace
    moves: list[tuple[Path, Path]] = []
    calls: list[float] = []
    remaining = iter(failures)

    def fake(src: Path, dst: Path) -> None:
        moves.append((src, dst))
        if (src, dst) == pair and (error := next(remaining, None)) is not None:
            raise error
        real_replace(src, dst)

    monkeypatch.setattr(build.os, "replace", fake)
    monkeypatch.setattr(build, "_sleep", calls.append)
    return moves, calls


def test_replace_runtime_retries_transient_error(_runtime_dirs, monkeypatch):
    source, target = _runtime_dirs
    moves, sleeps = _fail_replace(monkeypatch, (source, target), [PermissionError()] * 2)

    build._replace_runtime_directory(source, target)

    assert moves.count((source, target)) == 3
    assert (target / "version.txt").read_text(encoding="utf-8") == "new"
    assert not list(target.parent.glob(f".{target.name}.old-*"))
    assert sleeps == [0.1, 0.2]


def test_replace_runtime_restores_old_target_after_five_failures(_runtime_dirs, monkeypatch):
    source, target = _runtime_dirs
    failures = [PermissionError(f"blocked attempt {attempt}") for attempt in range(1, 6)]
    moves, sleeps = _fail_replace(monkeypatch, (source, target), failures)

    with pytest.raises(PermissionError) as raised:
        build._replace_runtime_directory(source, target)

    assert (target / "version.txt").read_text(encoding="utf-8") == "old"
    assert moves.count((source, target)) == 5
    assert raised.value is failures[-1]
    assert sleeps == [0.1, 0.2, 0.4, 0.8]


def test_replace_runtime_does_not_retry_keyboard_interrupt(tmp_path, monkeypatch):
    source, target = tmp_path / "incoming", tmp_path / "runtime"
    source.mkdir()
    moves, sleeps = _fail_replace(monkeypatch, (source, target), [KeyboardInterrupt()])

    with pytest.raises(KeyboardInterrupt):
        build._replace_runtime_directory(source, target)

    assert moves == [(source, target)]
    assert sleeps == []


def test_stale_cleanup_restores_newest_backup(tmp_path):
    target = tmp_path / "runtime"
    older = tmp_path / ".runtime.old-z"
    newer = tmp_path / ".runtime.old-a"
    for backup, version, mtime in ((older, "older", 1_000_000), (newer, "newer", 2_000_000)):
        backup.mkdir()
        (backup / "version.txt").write_text(version, encoding="utf-8")
        os.utime(backup, (mtime, mtime))

    build._remove_stale_runtime_dirs(target)

    assert (target / "version.txt").read_text(encoding="utf-8") == "newer"
    assert not older.exists()
    assert not newer.exists()


def test_stale_cleanup_leaves_existing_target_unchanged(tmp_path):
    target = tmp_path / "runtime"
    backup = tmp_path / ".runtime.old-backup"
    for path, version in ((target, "current"), (backup, "old")):
        path.mkdir()
        (path / "version.txt").write_text(version, encoding="utf-8")

    build._remove_stale_runtime_dirs(target)

    assert (target / "version.txt").read_text(encoding="utf-8") == "current"
    assert not backup.exists()


def test_stale_cleanup_keeps_backup_after_five_restore_failures(tmp_path, monkeypatch):
    target = tmp_path / "runtime"
    backup = tmp_path / ".runtime.old-backup"
    other_paths = [tmp_path / f".runtime.{kind}-stale" for kind in ("old", "build", "publish")]
    for path in [backup, *other_paths]:
        path.mkdir()
    (backup / "version.txt").write_text("old", encoding="utf-8")
    os.utime(other_paths[0], (1_000_000, 1_000_000))
    os.utime(backup, (2_000_000, 2_000_000))
    moves, sleeps = _fail_replace(monkeypatch, (backup, target), [PermissionError()] * 5)

    build._remove_stale_runtime_dirs(target)

    assert (backup / "version.txt").read_text(encoding="utf-8") == "old"
    assert not target.exists()
    assert all(not path.exists() for path in other_paths)
    assert moves == [(backup, target)] * 5
    assert sleeps == [0.1, 0.2, 0.4, 0.8]


def test_stale_cleanup_keeps_backups_when_metadata_is_unavailable(tmp_path, monkeypatch):
    target = tmp_path / "runtime"
    backup = tmp_path / ".runtime.old-backup"
    backup.mkdir()
    original_lstat = Path.lstat

    def lstat(path, *args, **kwargs):
        if path == backup:
            raise PermissionError("metadata unavailable")
        return original_lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", lstat)
    build._remove_stale_runtime_dirs(target)

    assert backup.exists()
    assert not target.exists()
