# IMPORTS
import hashlib
import json
import ntpath
import os
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


# CONFIG
_name_pattern = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_version_pattern = re.compile(r"^[0-9a-f]{16}$")
_sha256_pattern = re.compile(r"^[0-9a-f]{64}$")
_pending_file = "pending.json"
_pending_directory = ".staged-{version}"
_backup_directory = ".backup-{version}"


# FUNC
class ToolError(RuntimeError):
    """Raised when a local supplementary tool is unavailable or invalid."""


@dataclass(frozen=True)
class SyncResult:
    """Outcome of synchronizing supplementary tools."""

    updated: list[str]
    failed: dict[str, str]


class ToolStore:
    """Store verified supplementary tools beneath a client directory."""

    def __init__(
        self,
        base: Path,
        fetch_manifest: Callable[[], list[dict[str, Any]]],
        download: Callable[[str, str, Path, threading.Event], None],
    ) -> None:
        """Create a store using injected manifest and download functions."""
        self.base = Path(base)
        self.fetch_manifest = fetch_manifest
        self.download = download
        self._lock = threading.Lock()
        self._repair_all()

    @staticmethod
    def _validate_entry(entry: Any) -> tuple[str, str, list[tuple[str, int, str]]]:
        if not isinstance(entry, dict):
            raise ToolError("Ungültiger Manifest-Eintrag")
        name = entry.get("name")
        if not isinstance(name, str) or not _name_pattern.fullmatch(name):
            raise ToolError(f"Ungültiger Zusatzprogrammname: {name}")
        version = entry.get("version")
        if not isinstance(version, str) or not _version_pattern.fullmatch(version):
            raise ToolError(f"Ungültige Version für Zusatzprogramm {name}")
        raw_files = entry.get("files")
        if not isinstance(raw_files, list):
            raise ToolError(f"Ungültige Dateiliste für Zusatzprogramm {name}")

        files = []
        for item in raw_files:
            if not isinstance(item, dict):
                raise ToolError(f"Ungültige Datei für Zusatzprogramm {name}")
            path = item.get("path")
            if (
                not isinstance(path, str)
                or not path
                or "\\" in path
                or path.startswith("/")
                or bool(ntpath.splitdrive(path)[0])
                or any(part in {"", ".."} for part in path.split("/"))
            ):
                raise ToolError(f"Ungültiger Pfad für Zusatzprogramm {name}: {path}")
            size = item.get("size")
            digest = item.get("sha256")
            if type(size) is not int or size < 0 or not isinstance(digest, str) or not _sha256_pattern.fullmatch(digest):
                raise ToolError(f"Ungültige Dateiprüfung für Zusatzprogramm {name}: {path}")
            files.append((path, size, digest))
        return name, version, files

    @staticmethod
    def _safe_target(root: Path, relative_path: str) -> Path:
        if root.is_symlink() or root.parent.is_symlink() or root.parent.parent.is_symlink():
            raise ToolError(f"Unsicherer Dateipfad: {relative_path}")
        target = root.joinpath(*relative_path.split("/"))
        current = root
        for part in relative_path.split("/")[:-1]:
            current = current / part
            if current.is_symlink():
                raise ToolError(f"Unsicherer Dateipfad: {relative_path}")
        try:
            target.resolve(strict=False).relative_to(root.resolve(strict=False))
        except (OSError, RuntimeError, ValueError) as error:
            raise ToolError(f"Unsicherer Dateipfad: {relative_path}") from error
        return target

    @staticmethod
    def _has_expected_files(root: Path, files: list[tuple[str, int, str]]) -> bool:
        if root.is_symlink() or not root.is_dir():
            return False
        for relative_path, size, expected_hash in files:
            path = ToolStore._safe_target(root, relative_path)
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                    return False
                digest = hashlib.sha256()
                with path.open("rb") as source:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(block)
                if digest.hexdigest() != expected_hash:
                    return False
            except OSError:
                return False
        return True

    @staticmethod
    def _remove_path(path: Path) -> None:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def _read_current(tool_dir: Path) -> tuple[str, str] | None:
        current_file = tool_dir / "current.txt"
        if current_file.is_symlink():
            return None
        try:
            content = current_file.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        if _version_pattern.fullmatch(content):
            return content, content
        try:
            state = json.loads(content)
        except json.JSONDecodeError:
            return None
        if not isinstance(state, dict):
            return None
        version, directory = state.get("version"), state.get("directory")
        if not isinstance(version, str) or not _version_pattern.fullmatch(version):
            return None
        if not isinstance(directory, str) or not ToolStore._valid_directory(version, directory):
            return None
        return version, directory

    @staticmethod
    def _valid_directory(version: str, directory: str) -> bool:
        if directory == version or directory == _backup_directory.format(version=version):
            return True
        return bool(re.fullmatch(rf"\.staged-{version}(?:-[1-9][0-9]*)?", directory))

    @staticmethod
    def _current_version(tool_dir: Path) -> str:
        current = ToolStore._read_current(tool_dir)
        return current[0] if current is not None else ""

    @staticmethod
    def _has_version(tool_dir: Path, version: str) -> bool:
        version_dir = tool_dir / version
        return bool(_version_pattern.fullmatch(version)) and version_dir.is_dir() and not version_dir.is_symlink()

    @staticmethod
    def _has_directory(tool_dir: Path, directory: str) -> bool:
        path = tool_dir / directory
        return path.is_dir() and not path.is_symlink()

    @classmethod
    def _read_pending(cls, tool_dir: Path) -> tuple[str, str] | None:
        pending_file = tool_dir / _pending_file
        if pending_file.is_symlink():
            return None
        try:
            state = json.loads(pending_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        if not isinstance(state, dict):
            return None
        if state.get("action") == "remove":
            return "", ""
        version = state.get("version")
        directory = state.get("directory")
        if not isinstance(version, str) or not _version_pattern.fullmatch(version):
            return None
        if not isinstance(directory, str) or not cls._valid_directory(version, directory):
            return None
        if not cls._has_directory(tool_dir, directory):
            return None
        return version, directory

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        temporary_file = path.with_name(path.name + ".tmp")
        if temporary_file.is_symlink():
            raise ToolError(f"Unsicherer Ablagepfad: {temporary_file.name}")
        try:
            temporary_file.write_text(content, encoding="utf-8", newline="\n")
            os.replace(temporary_file, path)
        finally:
            try:
                temporary_file.unlink(missing_ok=True)
            except OSError:
                pass

    @classmethod
    def _write_pending(cls, tool_dir: Path, version: str, directory: str) -> None:
        content = json.dumps({"version": version, "directory": directory}, separators=(",", ":")) + "\n"
        cls._atomic_write(tool_dir / _pending_file, content)

    @classmethod
    def _write_removal(cls, tool_dir: Path) -> None:
        cls._atomic_write(tool_dir / _pending_file, '{"action":"remove"}\n')

    @classmethod
    def _write_current(cls, tool_dir: Path, version: str, directory: str | None = None) -> None:
        directory = directory or version
        content = version if directory == version else json.dumps(
            {"version": version, "directory": directory}, separators=(",", ":")
        )
        cls._atomic_write(tool_dir / "current.txt", content)

    def _repair_tool(self, tool_dir: Path) -> None:
        if tool_dir.is_symlink() or not tool_dir.is_dir():
            return
        current = self._read_current(tool_dir)
        if current is not None and self._has_directory(tool_dir, current[1]):
            return
        pending = self._read_pending(tool_dir)
        if pending is not None and pending != ("", ""):
            try:
                self._write_current(tool_dir, *pending)
                return
            except (OSError, ToolError):
                pass
        if current is not None:
            backup = _backup_directory.format(version=current[0])
            if self._has_directory(tool_dir, backup):
                try:
                    self._write_current(tool_dir, current[0], backup)
                    return
                except (OSError, ToolError):
                    pass
        try:
            backups = sorted(
                child.name for child in tool_dir.iterdir()
                if child.name.startswith(".backup-")
                and _version_pattern.fullmatch(child.name.removeprefix(".backup-"))
                and self._has_directory(tool_dir, child.name)
            )
        except OSError:
            backups = []
        if backups:
            backup = backups[-1]
            try:
                self._write_current(tool_dir, backup.removeprefix(".backup-"), backup)
                return
            except (OSError, ToolError):
                pass
        if current is None:
            try:
                versions = sorted(
                    child.name for child in tool_dir.iterdir()
                    if _version_pattern.fullmatch(child.name) and self._has_directory(tool_dir, child.name)
                )
            except OSError:
                versions = []
            if versions:
                try:
                    self._write_current(tool_dir, versions[-1])
                except (OSError, ToolError):
                    pass

    def _repair_all(self) -> None:
        tools_root = self.base / "tools"
        if tools_root.is_symlink() or not tools_root.is_dir():
            return
        try:
            tool_dirs = list(tools_root.iterdir())
        except OSError:
            return
        for tool_dir in tool_dirs:
            if _name_pattern.fullmatch(tool_dir.name):
                self._repair_tool(tool_dir)

    def _cleanup_tool(self, tool_dir: Path) -> None:
        if tool_dir.is_symlink() or not tool_dir.is_dir():
            return
        current = self._read_current(tool_dir)
        keep = {"current.txt", "current.txt.tmp", _pending_file, _pending_file + ".tmp"}
        if current is not None and self._has_directory(tool_dir, current[1]):
            keep.add(current[1])
        pending = self._read_pending(tool_dir)
        if pending is not None and pending != ("", ""):
            keep.add(pending[1])
        try:
            children = list(tool_dir.iterdir())
        except OSError:
            return
        for child in children:
            if child.name not in keep:
                self._remove_path(child)

    def _cleanup_all(self) -> None:
        tools_root = self.base / "tools"
        if tools_root.is_symlink() or not tools_root.is_dir():
            return
        try:
            tool_dirs = list(tools_root.iterdir())
        except OSError:
            return
        for tool_dir in tool_dirs:
            if _name_pattern.fullmatch(tool_dir.name):
                self._cleanup_tool(tool_dir)

    def _sync_entry(self, entry: Any, stop: threading.Event) -> tuple[str, bool]:
        name, version, files = self._validate_entry(entry)
        tools_root = self.base / "tools"
        tool_dir = tools_root / name
        if tools_root.is_symlink() or tool_dir.is_symlink():
            raise ToolError(f"Unsicherer Ablagepfad für Zusatzprogramm {name}")

        with self._lock:
            self._repair_tool(tool_dir)
            current = self._read_current(tool_dir)
            pending = self._read_pending(tool_dir)
            if pending == ("", ""):
                try:
                    (tool_dir / _pending_file).unlink(missing_ok=True)
                except OSError:
                    pass
                pending = None
            active_exists = current is not None and self._has_directory(tool_dir, current[1])
            if pending is not None and pending[0] == version and self._has_expected_files(tool_dir / pending[1], files):
                if current == pending:
                    try:
                        (tool_dir / _pending_file).unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._cleanup_tool(tool_dir)
                return name, False
            if current is not None and current[0] == version and self._has_expected_files(tool_dir / current[1], files):
                if pending is not None:
                    try:
                        (tool_dir / _pending_file).unlink(missing_ok=True)
                    except OSError:
                        pass
                self._cleanup_tool(tool_dir)
                return name, False

            directory = version
            if active_exists and current is not None and current[0] == version:
                directory = _pending_directory.format(version=version)
                index = 1
                while current[1] == directory:
                    directory = f".staged-{version}-{index}"
                    index += 1
            if pending is not None:
                try:
                    (tool_dir / _pending_file).unlink(missing_ok=True)
                except OSError:
                    pass
            version_dir = tool_dir / directory
            if version_dir.is_symlink():
                raise ToolError(f"Unsicherer Ablagepfad für Zusatzprogramm {name}")
            already_valid = self._has_expected_files(version_dir, files)

        if not already_valid:
            for relative_path, size, expected_hash in files:
                if stop.is_set():
                    return name, False
                target = self._safe_target(version_dir, relative_path)
                part_path = target.with_name(target.name + ".part")
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.parent.is_symlink() or part_path.is_symlink():
                        raise ToolError(f"Unsicherer Dateipfad: {relative_path}")
                    part_path.unlink(missing_ok=True)
                    self.download(name, relative_path, part_path, stop)
                    if stop.is_set():
                        part_path.unlink(missing_ok=True)
                        return name, False
                    digest = hashlib.sha256()
                    actual_size = 0
                    with part_path.open("rb") as source:
                        for block in iter(lambda: source.read(1024 * 1024), b""):
                            actual_size += len(block)
                            digest.update(block)
                    if actual_size != size or digest.hexdigest() != expected_hash:
                        part_path.unlink(missing_ok=True)
                        raise ToolError(f"Zusatzprogramm {name}: Prüfsumme stimmt nicht ({relative_path})")
                    os.replace(part_path, target)
                except (KeyboardInterrupt, SystemExit):
                    try:
                        part_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                except Exception:
                    try:
                        part_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise

        if stop.is_set():
            return name, False
        if not files:
            version_dir.mkdir(parents=True, exist_ok=True)
        if not self._has_expected_files(version_dir, files):
            return name, False
        with self._lock:
            if stop.is_set():
                return name, False
            tool_dir.mkdir(parents=True, exist_ok=True)
            self._repair_tool(tool_dir)
            current = self._read_current(tool_dir)
            active_exists = current is not None and self._has_directory(tool_dir, current[1])
            if not active_exists:
                self._write_pending(tool_dir, version, directory)
                self._write_current(tool_dir, version, directory)
                try:
                    (tool_dir / _pending_file).unlink(missing_ok=True)
                except OSError:
                    pass
            else:
                self._write_pending(tool_dir, version, directory)
            self._cleanup_tool(tool_dir)
        return name, True

    def sync(self, stop: threading.Event) -> SyncResult:
        """Download and verify supplementary tools without replacing active versions."""
        self._cleanup_all()
        try:
            manifest = self.fetch_manifest()
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as error:
            return SyncResult([], {"*": f"Liste der Zusatzprogramme nicht abrufbar: {error}"})
        if not isinstance(manifest, list):
            return SyncResult([], {"*": "Ungültige Liste der Zusatzprogramme"})

        updated: list[str] = []
        failed: dict[str, str] = {}
        active_names: set[str] = set()
        for entry in manifest:
            if stop.is_set():
                return SyncResult(updated, failed)
            name = entry.get("name") if isinstance(entry, dict) else None
            failure_key = name if isinstance(name, str) and name else "*"
            if isinstance(name, str) and _name_pattern.fullmatch(name):
                active_names.add(name)
            try:
                synced_name, changed = self._sync_entry(entry, stop)
                if changed:
                    updated.append(synced_name)
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception as error:
                failed[failure_key] = str(error) or error.__class__.__name__

        if stop.is_set():
            return SyncResult(updated, failed)
        tools_root = self.base / "tools"
        try:
            if tools_root.is_dir() and not tools_root.is_symlink():
                for tool_dir in tools_root.iterdir():
                    if _name_pattern.fullmatch(tool_dir.name) and tool_dir.name not in active_names and not tool_dir.is_symlink():
                        with self._lock:
                            self._write_removal(tool_dir)
        except OSError:
            pass
        self._cleanup_all()
        return SyncResult(updated, failed)

    def pending(self) -> frozenset[str]:
        """Return tool names with prepared versions or removals awaiting activation."""
        tools_root = self.base / "tools"
        if tools_root.is_symlink() or not tools_root.is_dir():
            return frozenset()
        names: set[str] = set()
        with self._lock:
            try:
                tool_dirs = list(tools_root.iterdir())
            except OSError:
                return frozenset()
            for tool_dir in tool_dirs:
                if not _name_pattern.fullmatch(tool_dir.name) or tool_dir.is_symlink():
                    continue
                pending = self._read_pending(tool_dir)
                if pending is None:
                    continue
                names.add(tool_dir.name)
        return frozenset(names)

    def activate_pending(self) -> frozenset[str]:
        """Activate prepared versions and removals after the caller confirms no host is running."""
        activated: set[str] = set()
        tools_root = self.base / "tools"
        if tools_root.is_symlink() or not tools_root.is_dir():
            return frozenset()
        with self._lock:
            try:
                tool_dirs = list(tools_root.iterdir())
            except OSError:
                return frozenset()
            for tool_dir in tool_dirs:
                if not _name_pattern.fullmatch(tool_dir.name) or tool_dir.is_symlink():
                    continue
                pending = self._read_pending(tool_dir)
                if pending is None:
                    self._cleanup_tool(tool_dir)
                    continue
                if pending == ("", ""):
                    self._remove_path(tool_dir)
                    if tool_dir.exists():
                        try:
                            self._write_removal(tool_dir)
                        except (OSError, ToolError):
                            pass
                    activated.add(tool_dir.name)
                    continue
                version, directory = pending
                current = self._read_current(tool_dir)
                if current != pending:
                    try:
                        self._write_current(tool_dir, version, directory)
                    except (OSError, ToolError):
                        continue
                try:
                    (tool_dir / _pending_file).unlink(missing_ok=True)
                except OSError:
                    pass
                activated.add(tool_dir.name)
                self._cleanup_tool(tool_dir)
        return frozenset(activated)

    def tool_path(self, name: str) -> Path:
        """Return the existing directory for the currently active tool version."""
        missing = ToolError(f"Zusatzprogramm fehlt: {name}")
        if not isinstance(name, str) or not _name_pattern.fullmatch(name):
            raise missing
        with self._lock:
            tools_root = self.base / "tools"
            tool_dir = tools_root / name
            if tools_root.is_symlink() or tool_dir.is_symlink():
                raise missing
            self._repair_tool(tool_dir)
            current = self._read_current(tool_dir)
            if current is not None and self._has_directory(tool_dir, current[1]):
                return tool_dir / current[1]
        raise missing
