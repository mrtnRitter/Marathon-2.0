"""Build, verify, and extract signed Marathon update packages."""

# IMPORTS
import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import sys
import sysconfig
import zipfile
import zlib
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


# CONFIG
app_name = "marathon-packaging"
app_version = "1.0"
package_format = 1
package_kind = "core"
package_python = "3.13"
package_platforms = ("linux_x86_64", "win_amd64")
client_file_names = ("MarathonWorker.exe", "client.json")
max_package_bytes = 500 * 1024 * 1024
_manifest_max_bytes = 10 * 1024 * 1024
_signature_max_bytes = 1024
_version_pattern = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
_commit_pattern = re.compile(r"[0-9a-fA-F]{40}\Z")
_created_at_pattern = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")


# EXCEPTIONS
class PackageError(Exception):
    """A package operation failed with a user-facing German message."""


# FUNC
def _public_key_bytes(public_key_b64: str) -> bytes:
    try:
        raw = base64.b64decode(public_key_b64, validate=True)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise PackageError("Öffentlicher Schlüssel ist ungültig") from exc
    if len(raw) != 32:
        raise PackageError("Öffentlicher Schlüssel ist ungültig")
    return raw


def public_key_id(public_key_b64: str) -> str:
    """Return the first 16 SHA-256 hex characters of a raw Ed25519 key."""
    return hashlib.sha256(_public_key_bytes(public_key_b64)).hexdigest()[:16]


def load_or_create_signing_key(key_path: Path) -> str:
    """Load a PKCS8 Ed25519 key or create it and return its Base64 public key."""
    key_path = Path(key_path)
    try:
        if key_path.exists():
            private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        else:
            key_path.parent.mkdir(parents=True, exist_ok=True)
            private_key = Ed25519PrivateKey.generate()
            key_path.write_bytes(private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ))
            if os.name == "posix":
                key_path.chmod(0o600)
    except (OSError, ValueError, TypeError) as exc:
        raise PackageError(f"Signierschlüssel kann nicht gelesen oder angelegt werden: {exc}") from exc
    if not isinstance(private_key, Ed25519PrivateKey):
        raise PackageError("Signierschlüssel ist kein Ed25519-Schlüssel")
    raw_public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw_public_key).decode("ascii")


def runtime_platform() -> tuple[str, str]:
    """Return the current Python major/minor and normalized platform tag."""
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    platform = sysconfig.get_platform().translate(str.maketrans({"-": "_", ".": "_"}))
    return python, platform


def _valid_package_path(path: str) -> bool:
    if "\\" in path:
        return False
    parts = path.split("/")
    if any(part in ("", "..") for part in parts):
        return False
    if parts[0] == "client":
        return len(parts) == 2 and parts[1] in client_file_names
    if parts[0] == "client-tools":
        return len(parts) >= 3 and parts[1] == "marathon-runtime" and all(part != "." for part in parts)
    if not path.startswith(("app/", "wheels/")):
        return False
    return not path.startswith("wheels/") or (len(parts) == 2 and path.endswith(".whl"))


def _client_tools_payload_files(directory: Path) -> dict[str, Path]:
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise _damage_path("client-tools")
    files = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            raise _damage_path(f"client-tools/{relative}")
        if path.is_file():
            files[relative] = path
    return files


def _file_metadata(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    try:
        with Path(path).open("rb") as source:
            while chunk := source.read(1024 * 1024):
                size += len(chunk)
                digest.update(chunk)
    except OSError as exc:
        raise PackageError(f"Datei kann nicht gelesen werden: {path} ({exc})") from exc
    return size, digest.hexdigest()


def _write_archive_file(archive: zipfile.ZipFile, archive_path: str, source_path: Path,
                        expected_size: int, expected_sha256: str) -> None:
    info = zipfile.ZipInfo(f"payload/{archive_path}")
    info.compress_type = zipfile.ZIP_DEFLATED
    digest = hashlib.sha256()
    size = 0
    try:
        with Path(source_path).open("rb") as source, archive.open(info, "w") as target:
            while chunk := source.read(1024 * 1024):
                target.write(chunk)
                size += len(chunk)
                digest.update(chunk)
    except OSError as exc:
        raise PackageError(f"Datei kann nicht gelesen werden: {source_path} ({exc})") from exc
    if size != expected_size or digest.hexdigest() != expected_sha256:
        raise PackageError(f"Datei wurde während des Paketbaus geändert: {source_path}")


def build_package(app_files: Mapping[str, Path], wheel_files: Sequence[Path], version: str,
                  commit: str, key_path: Path, out_dir: Path,
                  created_at: datetime | None = None, *,
                  client_files: Mapping[str, Path] | None = None,
                  client_tools_files: Mapping[str, Path] | None = None,
                  python: str = package_python,
                  platforms: Sequence[str] = package_platforms) -> Path:
    """Create a signed update ZIP; client tool paths are relative to client_tools_files."""
    if not isinstance(version, str) or _version_pattern.fullmatch(version) is None:
        raise PackageError("Version muss dem Format X.Y.Z entsprechen")
    if not isinstance(commit, str) or _commit_pattern.fullmatch(commit) is None:
        raise PackageError("Commit muss aus 40 Hexzeichen bestehen")
    if client_files is not None and set(client_files) != set(client_file_names):
        raise PackageError("Worker-Client braucht MarathonWorker.exe und client.json")

    payload_files: dict[str, Path] = {}
    for repo_path, source_path in app_files.items():
        package_path = f"app/{repo_path}"
        if not _valid_package_path(package_path):
            raise PackageError(f"Paket ist beschädigt: {package_path}")
        payload_files[package_path] = Path(source_path)
    for wheel_path in wheel_files:
        wheel_path = Path(wheel_path)
        package_path = f"wheels/{wheel_path.name}"
        if not _valid_package_path(package_path):
            raise PackageError(f"Paket ist beschädigt: {package_path}")
        if package_path in payload_files:
            raise PackageError(f"Paketdatei ist doppelt: {package_path}")
        payload_files[package_path] = wheel_path
    if client_files is not None:
        for name in client_file_names:
            package_path = f"client/{name}"
            payload_files[package_path] = Path(client_files[name])
    if client_tools_files is not None:
        if client_files is None:
            raise _damage_path("client-tools/marathon-runtime")
        for relative, source_path in client_tools_files.items():
            package_path = f"client-tools/{relative}"
            if not _valid_package_path(package_path):
                raise _damage_path(package_path)
            payload_files[package_path] = Path(source_path)
        if "client-tools/marathon-runtime/runtime.json" not in payload_files:
            raise _damage_path("client-tools/marathon-runtime/runtime.json")

    out_dir = Path(out_dir)
    package_path = out_dir / f"marathon-{version}.mpkg"
    if package_path.exists():
        raise PackageError(f"Paket für Version {version} existiert bereits – app_version erhöhen")

    public_key = load_or_create_signing_key(Path(key_path))
    try:
        private_key = serialization.load_pem_private_key(Path(key_path).read_bytes(), password=None)
    except (OSError, ValueError, TypeError) as exc:
        raise PackageError(f"Signierschlüssel kann nicht gelesen werden: {exc}") from exc
    file_records = []
    for path in sorted(payload_files):
        size, sha256 = _file_metadata(payload_files[path])
        file_records.append({"path": path, "size": size, "sha256": sha256})
    timestamp = created_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    timestamp = timestamp.astimezone(timezone.utc).replace(microsecond=0)
    manifest = {
        "format": package_format,
        "kind": package_kind,
        "version": version,
        "created_at": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit,
        "key_id": public_key_id(public_key),
        "python": python,
        "platforms": sorted(set(platforms)),
        "files": file_records,
    }
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
    signature = base64.b64encode(private_key.sign(manifest_bytes)).decode("ascii").encode("ascii")
    part_path = package_path.with_name(package_path.name + ".part")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(part_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", manifest_bytes)
            archive.writestr("manifest.sig", signature)
            records_by_path = {item["path"]: item for item in file_records}
            for path in sorted(payload_files):
                record = records_by_path[path]
                _write_archive_file(archive, path, payload_files[path], record["size"], record["sha256"])
        if part_path.stat().st_size > max_package_bytes:
            raise PackageError("Paket ist größer als 500 MB")
        if package_path.exists():
            raise PackageError(f"Paket für Version {version} existiert bereits – app_version erhöhen")
        part_path.replace(package_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError(f"Update-Paket kann nicht geschrieben werden: {exc}") from exc
    finally:
        if part_path.exists():
            part_path.unlink()
    return package_path


def _manifest_is_valid(manifest: Any) -> bool:
    if not isinstance(manifest, dict):
        return False
    required = {
        "format": int,
        "kind": str,
        "version": str,
        "created_at": str,
        "commit": str,
        "key_id": str,
        "python": str,
        "platforms": list,
        "files": list,
    }
    for name, value_type in required.items():
        if name not in manifest or not isinstance(manifest[name], value_type):
            return False
    if isinstance(manifest["format"], bool) or manifest["format"] != package_format:
        return False
    if manifest["kind"] != package_kind or _version_pattern.fullmatch(manifest["version"]) is None:
        return False
    if not manifest["platforms"] or any(not isinstance(item, str) or not item for item in manifest["platforms"]):
        return False
    if _commit_pattern.fullmatch(manifest["commit"]) is None:
        return False
    if _created_at_pattern.fullmatch(manifest["created_at"]) is None:
        return False
    try:
        datetime.strptime(manifest["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    for item in manifest["files"]:
        if not isinstance(item, dict):
            return False
        if not isinstance(item.get("path"), str):
            return False
        if not isinstance(item.get("size"), int) or isinstance(item.get("size"), bool) or item["size"] < 0:
            return False
        if not isinstance(item.get("sha256"), str):
            return False
    return True


def _read_limited(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:
        raise ValueError("Eintrag ist zu groß")
    with archive.open(info) as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Eintrag ist zu groß")
    return data


def _damage_path(path: str) -> PackageError:
    return PackageError(f"Paket ist beschädigt: {path}")


def _display_zip_path(name: str) -> str:
    return name.removeprefix("payload/")


def _validate_archive_layout(archive: zipfile.ZipFile, manifest: Mapping[str, Any]) -> dict[str, zipfile.ZipInfo]:
    records = manifest["files"]
    paths = [item["path"] for item in records]
    for path in paths:
        if not _valid_package_path(path):
            raise _damage_path(path)
    seen_paths: set[str] = set()
    for path in paths:
        if path in seen_paths:
            raise _damage_path(path)
        seen_paths.add(path)
    if paths != sorted(paths):
        first_out_of_order = next(path for index, path in enumerate(paths) if index and paths[index - 1] > path)
        raise _damage_path(first_out_of_order)
    client_paths = {path for path in paths if path.startswith("client/")}
    if len(client_paths) == 1:
        included_path = next(iter(client_paths))
        missing_name = next(name for name in client_file_names if f"client/{name}" != included_path)
        raise _damage_path(f"client/{missing_name}")
    runtime_paths = {path for path in paths if path.startswith("client-tools/marathon-runtime/")}
    if runtime_paths and not client_paths:
        raise _damage_path("client-tools/marathon-runtime")
    if runtime_paths and "client-tools/marathon-runtime/runtime.json" not in runtime_paths:
        raise _damage_path("client-tools/marathon-runtime/runtime.json")

    infos = archive.infolist()
    by_name: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        if info.filename in by_name:
            raise _damage_path(_display_zip_path(info.filename))
        by_name[info.filename] = info
    expected = {"manifest.json", "manifest.sig", *(f"payload/{path}" for path in paths)}
    actual = set(by_name)
    for name in sorted(actual - expected):
        raise _damage_path(_display_zip_path(name))
    for name in sorted(expected - actual):
        raise _damage_path(_display_zip_path(name))
    for path in paths:
        info = by_name[f"payload/{path}"]
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise _damage_path(path)
    return {path: by_name[f"payload/{path}"] for path in paths}


def _verify_payload(archive: zipfile.ZipFile, manifest: Mapping[str, Any],
                    payload_infos: Mapping[str, zipfile.ZipInfo]) -> None:
    records = {item["path"]: item for item in manifest["files"]}
    for path, info in payload_infos.items():
        record = records[path]
        digest = hashlib.sha256()
        size = 0
        try:
            with archive.open(info) as source:
                remaining = record["size"] + 1
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    size += len(chunk)
                    digest.update(chunk)
        except (OSError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
            raise _damage_path(path) from exc
        if size != record["size"] or digest.hexdigest() != record["sha256"]:
            raise _damage_path(path)


def verify_package(package_path: Path, trusted_keys: Sequence[str]) -> dict:
    """Check package structure, trusted signature, and payload integrity in order."""
    package_path = Path(package_path)
    try:
        archive = zipfile.ZipFile(package_path, "r")
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise PackageError("Paket ist beschädigt") from exc
    with archive:
        names = [info.filename for info in archive.infolist()]
        if "manifest.json" not in names or "manifest.sig" not in names:
            raise PackageError("Paket ist beschädigt")
        manifest_info = next(info for info in archive.infolist() if info.filename == "manifest.json")
        signature_info = next(info for info in archive.infolist() if info.filename == "manifest.sig")
        try:
            manifest_bytes = _read_limited(archive, manifest_info, _manifest_max_bytes)
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError, EOFError,
                RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
            raise PackageError("Paket ist beschädigt") from exc
        if not _manifest_is_valid(manifest):
            raise PackageError("Paket ist beschädigt")

        try:
            signature_bytes = _read_limited(archive, signature_info, _signature_max_bytes)
            signature = base64.b64decode(signature_bytes, validate=True)
        except (OSError, ValueError, binascii.Error, TypeError, EOFError,
                RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
            raise PackageError("Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert") from exc
        trusted = False
        for public_key_b64 in trusted_keys:
            try:
                raw_key = base64.b64decode(public_key_b64, validate=True)
                if len(raw_key) != 32:
                    continue
                public_key = Ed25519PublicKey.from_public_bytes(raw_key)
                public_key.verify(signature, manifest_bytes)
                if manifest["key_id"] == hashlib.sha256(raw_key).hexdigest()[:16]:
                    trusted = True
                    break
            except (binascii.Error, ValueError, TypeError, InvalidSignature):
                continue
        if not trusted:
            raise PackageError("Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert")

        payload_infos = _validate_archive_layout(archive, manifest)
        _verify_payload(archive, manifest, payload_infos)
        return manifest


def _version_tuple(version: str) -> tuple[int, int, int]:
    return tuple(int(part) for part in version.split("."))


def check_compatibility(manifest: Mapping[str, Any], installed_version: str,
                        python: str | None = None, platform: str | None = None) -> None:
    """Raise PackageError when Python, platform, or installed version is incompatible."""
    current_python, current_platform = runtime_platform()
    python = current_python if python is None else python
    platform = current_platform if platform is None else platform
    version = manifest["version"]
    if manifest["python"] != python or platform not in manifest["platforms"]:
        raise PackageError(f"Paket passt nicht zu diesem Server: Python {python} / {platform}")
    if _version_tuple(version) <= _version_tuple(installed_version):
        raise PackageError(f"Version {version} ist nicht neuer als {installed_version}")


def _remove_path(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def extract_package(package_path: Path, manifest: Mapping[str, Any], target_dir: Path) -> None:
    """Extract a previously verified package into a staged directory atomically."""
    target_dir = Path(target_dir)
    if target_dir.exists() or target_dir.is_symlink():
        raise PackageError("Update-Ablage existiert bereits")
    part_dir = target_dir.with_name(target_dir.name + ".part")
    _remove_path(part_dir)
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        if not _manifest_is_valid(dict(manifest)):
            raise PackageError("Paket ist beschädigt")
        with zipfile.ZipFile(package_path, "r") as archive:
            payload_infos = _validate_archive_layout(archive, manifest)
            manifest_info = next(info for info in archive.infolist() if info.filename == "manifest.json")
            manifest_bytes = _read_limited(archive, manifest_info, _manifest_max_bytes)
            if json.loads(manifest_bytes.decode("utf-8")) != dict(manifest):
                raise PackageError("Paket ist beschädigt")
            part_dir.mkdir(parents=True)
            app_dir = part_dir / "app"
            wheels_dir = part_dir / "wheels"
            app_dir.mkdir()
            wheels_dir.mkdir()
            (part_dir / "manifest.json").write_bytes(manifest_bytes)
            for record in manifest["files"]:
                package_path_text = record["path"]
                destination = part_dir.joinpath(*PurePosixPath(package_path_text).parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                size = 0
                try:
                    with archive.open(payload_infos[package_path_text]) as source, destination.open("wb") as target:
                        remaining = record["size"] + 1
                        while remaining:
                            chunk = source.read(min(1024 * 1024, remaining))
                            if not chunk:
                                break
                            target.write(chunk)
                            remaining -= len(chunk)
                            size += len(chunk)
                            digest.update(chunk)
                except (OSError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
                    raise _damage_path(package_path_text) from exc
                if size != record["size"] or digest.hexdigest() != record["sha256"]:
                    raise _damage_path(package_path_text)
        part_dir.replace(target_dir)
    except (zipfile.BadZipFile, OSError, ValueError, UnicodeDecodeError, EOFError,
            RuntimeError, zlib.error) as exc:
        raise PackageError("Paket ist beschädigt") from exc
    finally:
        if part_dir.exists() or part_dir.is_symlink():
            _remove_path(part_dir)


# MAIN
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m marathon.packaging")
    commands = parser.add_subparsers(dest="command", required=True)
    key_parser = commands.add_parser("key")
    key_parser.add_argument("--key", type=Path, required=True)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("--version", required=True)
    build_parser.add_argument("--commit", required=True)
    build_parser.add_argument("--root", type=Path, required=True)
    build_parser.add_argument("--files", type=Path, required=True)
    build_parser.add_argument("--wheels", type=Path, required=True)
    build_parser.add_argument("--client", type=Path)
    build_parser.add_argument("--client-tools", type=Path)
    build_parser.add_argument("--key", type=Path, required=True)
    build_parser.add_argument("--out", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the package key or build command and print the specified output."""
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command == "key":
            public_key = load_or_create_signing_key(arguments.key)
            print(f"Öffentlicher Schlüssel: {public_key}")
            print("In Prod unter [packages] trusted_keys in config/marathon.local.toml eintragen")
            return 0

        relative_paths = arguments.files.read_text(encoding="utf-8").splitlines()
        app_files = {relative: arguments.root / relative for relative in relative_paths}
        wheel_files = sorted(
            (path for path in arguments.wheels.iterdir() if path.is_file() and path.suffix == ".whl"),
            key=lambda path: path.name,
        )
        client_files = None if arguments.client is None else {
            name: arguments.client / name for name in client_file_names
        }
        client_tools_files = (
            None if arguments.client_tools is None else _client_tools_payload_files(arguments.client_tools)
        )
        package_path = build_package(
            app_files,
            wheel_files,
            arguments.version,
            arguments.commit,
            arguments.key,
            arguments.out,
            client_files=client_files,
            client_tools_files=client_tools_files,
        )
        print(f"Update-Paket: {package_path}")
        return 0
    except PackageError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Fehler: Eingabedatei kann nicht gelesen werden: {exc}", file=sys.stderr)
        return 1


# EXEC
if __name__ == "__main__":
    raise SystemExit(main())
