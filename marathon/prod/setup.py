"""Interactive first-time setup for offline production installers."""

# IMPORTS
import argparse
import importlib
import os
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable

from marathon.prod import linux
from marathon.server.config import normalize_public_url, normalize_trusted_keys


# CONFIG


# EXCEPTIONS
class SetupAbort(Exception):
    """Abort setup with a message intended for the user."""


# FUNC
def ask_install_dir(
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
    default: Path = Path(r"C:\Marathon"),
) -> Path:
    """Ask for an absent or empty installation directory."""
    while True:
        value = input_fn("Installationsordner [C:\\Marathon]:")
        target = Path(value) if value.strip() else default
        if target.exists():
            if target.is_dir() and (target / "run.py").exists():
                raise SetupAbort(linux.already_installed_text.format(root=target))
            if not target.is_dir() or any(target.iterdir()):
                print_fn(f"Ordner ist nicht leer: {target}")
                continue
        return target


def ask_public_url(input_fn: Callable[[str], str], print_fn: Callable[[str], None]) -> str:
    """Ask for a valid public HTTPS origin."""
    while True:
        try:
            return normalize_public_url(input_fn("Öffentliche Adresse (z. B. https://marathon.firma.de):"))
        except ValueError as error:
            print_fn(str(error))


def ask_trusted_key(input_fn: Callable[[str], str], print_fn: Callable[[str], None]) -> str:
    """Ask for exactly one valid update signing key."""
    while True:
        try:
            return normalize_trusted_keys([input_fn("Update-Schlüssel aus Dev (python build.py --package-key):")])[0]
        except ValueError as error:
            print_fn(str(error))


def confirm(
    lines: list[str],
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
) -> bool:
    """Show the setup summary and ask whether to start installation."""
    for line in lines:
        print_fn(line)
    return input_fn("Installation starten? [j/N] ").casefold() in ("j", "ja")


def local_config_text(public_url: str, trusted_key: str) -> str:
    """Return the local production configuration block."""
    return (
        '[instance]\nrole = "prod"\n\n'
        f'[proxy]\npublic_url = "{public_url}"\n\n'
        f'[packages]\ntrusted_keys = ["{trusted_key}"]\n'
    )


def write_local_config(root: Path, public_url: str, trusted_key: str) -> None:
    """Write the production overrides using UTF-8 and LF line endings."""
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "marathon.local.toml").write_text(
        local_config_text(public_url, trusted_key), encoding="utf-8", newline="\n"
    )


def _validate_zip_member(name: str) -> None:
    normalized = name.replace("\\", "/")
    posix_path = PurePosixPath(normalized)
    windows_path = PureWindowsPath(name)
    if (
        posix_path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
        or ".." in posix_path.parts
        or ".." in windows_path.parts
    ):
        raise ValueError(f"Unsicherer Pfad im Installer: {name}")


def extract_windows_payload(payload_zip: Path, target: Path) -> None:
    """Safely unpack the Windows payload and its bundled Python runtime."""
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(payload_zip) as archive:
        for member in archive.infolist():
            _validate_zip_member(member.filename)
        archive.extractall(target)
    python_archive = target / ".build" / "python.tar.gz"
    tools_dir = target / ".tools"
    with tarfile.open(python_archive, "r:gz") as archive:
        archive.extractall(tools_dir, filter="data")
    if not (tools_dir / "python" / "python.exe").is_file():
        raise ValueError("Python fehlt im Installer")


def _is_windows() -> bool:
    """Return whether setup is running on Windows."""
    return os.name == "nt"


def _question_values(
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
    install_dir: Path | None = None,
) -> tuple[str, str] | None:
    try:
        public_url = ask_public_url(input_fn, print_fn)
        trusted_key = ask_trusted_key(input_fn, print_fn)
        lines = [] if install_dir is None else [f"Installationsordner: {install_dir}"]
        lines.extend((f"Öffentliche Adresse: {public_url}", f"Update-Schlüssel: {trusted_key}"))
        if not confirm(lines, input_fn, print_fn):
            print_fn("Abgebrochen, nichts geändert")
            return None
        return public_url, trusted_key
    except (EOFError, KeyboardInterrupt):
        print_fn("Abgebrochen, nichts geändert")
        return None


def _linux_main(
    argv: list[str] | None,
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.root.exists():
        print_fn(linux.already_installed_text.format(root=args.root))
        return 1
    values = _question_values(input_fn, print_fn, args.root)
    if values is None:
        return 1
    public_url, trusted_key = values
    try:
        write_local_config(args.source, public_url, trusted_key)
    except OSError as error:
        print_fn(f"Installation fehlgeschlagen: {error}")
        return 1
    return linux.install(args.source, root=args.root)


def _windows_main(
    argv: list[str] | None,
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", type=Path)
    args = parser.parse_args(argv)
    payload_dir = getattr(sys, "_MEIPASS", None)
    if payload_dir is not None:
        payload_zip = Path(payload_dir) / "payload.zip"
    elif args.payload is not None:
        payload_zip = args.payload
    else:
        print_fn("Payload fehlt: --payload FILE")
        return 1

    try:
        target = ask_install_dir(input_fn, print_fn)
    except SetupAbort as error:
        print_fn(str(error))
        return 1
    values = _question_values(input_fn, print_fn, target)
    if values is None:
        return 1
    public_url, trusted_key = values
    try:
        windows = importlib.import_module("marathon.prod.windows")
        target.mkdir(parents=True, exist_ok=True)
        extract_windows_payload(payload_zip, target)
        write_local_config(target, public_url, trusted_key)
    except Exception as error:
        print_fn(f"Installation fehlgeschlagen: {error}")
        try:
            if target.exists():
                shutil.rmtree(target)
        except OSError as rollback_error:
            print_fn(f"Rückbau unvollständig: {rollback_error}")
        return 1

    try:
        return windows.install(target, public_url, remove_target_on_failure=True)
    except Exception as error:
        print_fn(f"Installation fehlgeschlagen: {error}")
        return 1


def main(
    argv: list[str] | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
) -> int:
    """Run first-time setup and hand off to the platform installer."""
    if not _is_windows():
        try:
            return _linux_main(argv, input_fn, print_fn)
        except (EOFError, KeyboardInterrupt):
            print_fn("Abgebrochen, nichts geändert")
            return 1
    try:
        try:
            return _windows_main(argv, input_fn, print_fn)
        except (EOFError, KeyboardInterrupt):
            print_fn("Abgebrochen, nichts geändert")
            return 1
    finally:
        try:
            input_fn("Enter zum Schließen")
        except (EOFError, KeyboardInterrupt):
            pass


# EXEC
if __name__ == "__main__":
    sys.exit(main())
