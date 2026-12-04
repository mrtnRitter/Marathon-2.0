"""Build deterministic payload archives for offline production installers."""

# IMPORTS
import os
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath


# CONFIG


# FUNC
def _archive_path(name: str) -> str:
    """Validate and normalize a cross-platform relative archive path."""
    path = PurePosixPath(name)
    windows_path = PureWindowsPath(name)
    if (
        not name
        or path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
        or ".." in path.parts
        or ".." in windows_path.parts
    ):
        raise ValueError(f"Unsicherer Payload-Pfad: {name}")
    normalized = path.as_posix()
    if normalized in ("", "."):
        raise ValueError(f"Ungültiger Payload-Pfad: {name}")
    return normalized


def _validated_entries(entries: list[tuple[str, Path]]) -> list[tuple[str, Path]]:
    normalized = [(_archive_path(name), path) for name, path in entries]
    names = [name for name, _ in normalized]
    if len(names) != len(set(names)):
        raise ValueError("Doppelte Zielpfade im Installer-Payload")
    return sorted(normalized, key=lambda entry: entry[0])


def _temporary_path(out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{out_path.name}.", suffix=".tmp", dir=out_path.parent)
    os.close(descriptor)
    return Path(name)


def payload_entries(
    root: Path,
    files: list[str],
    wheels_dir: Path,
    archives: list[Path],
    python_archive: Path,
) -> list[tuple[str, Path]]:
    """Map repository files and downloaded assets to installer-relative paths."""
    entries = [(PurePosixPath(name).as_posix(), root / Path(name)) for name in files]
    entries.extend((f".build/wheels/{path.name}", path) for path in wheels_dir.iterdir() if path.is_file())
    entries.extend((f".build/downloads/{path.name}", path) for path in archives)
    entries.append((".build/python.tar.gz", python_archive))
    return _validated_entries(entries)


def write_linux_installer(entries: list[tuple[str, Path]], out_path: Path, header: str) -> None:
    """Write a self-extracting shell installer followed by a normalized tar.gz."""
    safe_entries = _validated_entries(entries)
    temporary = _temporary_path(out_path)
    header_bytes = header.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    if not header_bytes.endswith(b"\n"):
        header_bytes += b"\n"
    try:
        with temporary.open("wb") as output:
            output.write(header_bytes)
            with tarfile.open(fileobj=output, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
                for name, source in safe_entries:
                    size = source.stat().st_size
                    info = tarfile.TarInfo(name)
                    info.size = size
                    info.mode = 0o644
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    info.mtime = 0
                    with source.open("rb") as file:
                        archive.addfile(info, file)
        temporary.chmod(0o755)
        os.replace(temporary, out_path)
    finally:
        temporary.unlink(missing_ok=True)


def write_windows_payload(entries: list[tuple[str, Path]], zip_path: Path) -> None:
    """Write a compressed ZIP payload using safe POSIX archive paths."""
    safe_entries = _validated_entries(entries)
    temporary = _temporary_path(zip_path)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, source in safe_entries:
                archive.write(source, arcname=name)
        os.replace(temporary, zip_path)
    finally:
        temporary.unlink(missing_ok=True)


def pyinstaller_command(
    client_python: Path,
    root: Path,
    payload_zip: Path,
    icon: Path,
    work_dir: Path,
    dist_dir: Path,
    name: str,
) -> list[str]:
    """Return the PyInstaller command for the production setup executable."""
    return [
        str(client_python), "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console",
        "--name", name, "--icon", str(icon), "--add-data", f"{payload_zip}{os.pathsep}.",
        "--paths", str(root), "--hidden-import", "marathon.prod.windows", "--distpath", str(dist_dir),
        "--workpath", str(work_dir), "--specpath", str(work_dir), str(root / "marathon/prod/setup.py"),
    ]
