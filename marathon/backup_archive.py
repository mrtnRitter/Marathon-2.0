# IMPORTS
import base64
import hashlib
import json
import secrets
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Callable, Iterable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt


# CONFIG
magic_line = b"MARATHON-BACKUP 1\n"
_SALT_SIZE = 16
_NONCE_PREFIX_SIZE = 7
_TAG_SIZE = 16
_MAX_HEADER_SIZE = 65536
_KDF_N = 32768
_KDF_R = 8
_KDF_P = 1
_KEY_SIZE = 32
_MAX_BLOCK_INDEX = 0xFFFFFFFF


# EXCEPTIONS
class BackupArchiveError(ValueError):
    """A backup archive is invalid or cannot be restored safely."""


class BackupStopped(Exception):
    """The caller requested that backup processing stop."""


# FUNC
def _check_stop(should_stop: Callable[[], bool]) -> None:
    if should_stop():
        raise BackupStopped("Backup processing stopped")


def _read_up_to(source: BinaryIO, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        block = source.read(size - len(chunks))
        if not block:
            break
        chunks.extend(block)
    return bytes(chunks)


def _write_all(target: BinaryIO, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(view):
        count = target.write(view[written:])
        if count is None:
            count = len(view) - written
        if count <= 0:
            raise OSError("Backup output did not accept data")
        written += count


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _decode_base64(value: Any, expected_size: int) -> bytes:
    if not isinstance(value, str):
        raise ValueError("Invalid base64 value")
    decoded = base64.b64decode(value, validate=True)
    if len(decoded) != expected_size:
        raise ValueError("Invalid base64 size")
    return decoded


def _read_header_parts(source: BinaryIO, prefix: bytes = b"") -> tuple[dict[str, Any], bytes]:
    try:
        first_line = prefix + _read_up_to(source, len(magic_line) - len(prefix))
        if first_line != magic_line:
            raise ValueError("Invalid magic line")
        header_line = source.readline(_MAX_HEADER_SIZE + 1)
        if (
            len(header_line) > _MAX_HEADER_SIZE
            or not header_line.endswith(b"\n")
            or b"\r" in header_line
        ):
            raise ValueError("Invalid header line")
        header = json.loads(header_line[:-1].decode("utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(header, dict) or type(header.get("format")) is not int or header["format"] != 1:
            raise ValueError("Invalid header")
        for name in ("version", "role", "created_at", "trigger"):
            if not isinstance(header.get(name), str):
                raise ValueError("Invalid header field")
        kdf = header.get("kdf")
        if (
            not isinstance(kdf, dict)
            or kdf.get("name") != "scrypt"
            or kdf.get("n") != _KDF_N
            or kdf.get("r") != _KDF_R
            or kdf.get("p") != _KDF_P
        ):
            raise ValueError("Invalid KDF")
        _decode_base64(kdf.get("salt"), _SALT_SIZE)
        chunk_size = header.get("chunk_size")
        if (
            isinstance(chunk_size, bool)
            or not isinstance(chunk_size, int)
            or chunk_size < 1
            or chunk_size > 0xFFFFFFFF - _TAG_SIZE
        ):
            raise ValueError("Invalid chunk size")
        _decode_base64(header.get("nonce_prefix"), _NONCE_PREFIX_SIZE)
        header["encrypted"] = True
        return header, magic_line + header_line
    except Exception as exc:
        raise BackupArchiveError("Keine Marathon-Backup-Datei") from exc


def _derive_key(password: str, salt: bytes) -> bytes:
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    return Scrypt(salt=salt, length=_KEY_SIZE, n=_KDF_N, r=_KDF_R, p=_KDF_P).derive(password.encode("utf-8"))


def _nonce(prefix: bytes, block_index: int, final: bool) -> bytes:
    if block_index > _MAX_BLOCK_INDEX:
        raise BackupArchiveError("Backup ist beschädigt")
    return prefix + block_index.to_bytes(4, "big") + bytes((1 if final else 0,))


def _decrypt_first_block(source: BinaryIO, header: dict[str, Any], aad: bytes, password: str) -> None:
    prefix_bytes = _read_up_to(source, 4)
    if not prefix_bytes:
        raise BackupArchiveError("Backup ist unvollständig")
    if len(prefix_bytes) != 4:
        raise BackupArchiveError("Backup ist unvollständig")
    length = int.from_bytes(prefix_bytes, "big")
    if length > header["chunk_size"] + _TAG_SIZE:
        raise BackupArchiveError("Backup ist beschädigt")
    ciphertext = _read_up_to(source, length)
    if len(ciphertext) != length:
        raise BackupArchiveError("Backup ist unvollständig")

    salt = _decode_base64(header["kdf"]["salt"], _SALT_SIZE)
    prefix = _decode_base64(header["nonce_prefix"], _NONCE_PREFIX_SIZE)
    aes = AESGCM(_derive_key(password, salt))
    for final in (False, True):
        try:
            aes.decrypt(_nonce(prefix, 0, final), ciphertext, aad)
            return
        except InvalidTag:
            continue
    raise BackupArchiveError("Passwort falsch oder Backup beschädigt")


def _validate_entry_name(name: Any) -> str:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise ValueError(f"Unzulässiger Backup-Pfad: {name}")
    path = PurePosixPath(name)
    parts = name.split("/")
    if path.is_absolute() or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Unzulässiger Backup-Pfad: {name}")
    if name in {"manifest.json", "db.dump", "settings.json"}:
        return name
    if len(parts) >= 2 and parts[0] == "files":
        return name
    raise ValueError(f"Unzulässiger Backup-Pfad: {name}")


def _validate_archive_name(name: str) -> None:
    try:
        _validate_entry_name(name)
    except (TypeError, ValueError) as exc:
        raise BackupArchiveError(f"Backup ist beschädigt: {name}") from exc


class _EncryptedWriter:
    def __init__(
        self,
        target: BinaryIO,
        aes: AESGCM,
        aad: bytes,
        nonce_prefix: bytes,
        chunk_size: int,
        should_stop: Callable[[], bool],
    ) -> None:
        self.target = target
        self.aes = aes
        self.aad = aad
        self.nonce_prefix = nonce_prefix
        self.chunk_size = chunk_size
        self.should_stop = should_stop
        self.buffer = bytearray()
        self.block_index = 0
        self.finished = False

    def write(self, data: bytes | bytearray | memoryview) -> int:
        if self.finished:
            raise ValueError("Backup stream is already finalized")
        view = memoryview(data)
        offset = 0
        while offset < len(view):
            if len(self.buffer) == self.chunk_size:
                self._emit(bytes(self.buffer), final=False)
                self.buffer.clear()
            count = min(self.chunk_size - len(self.buffer), len(view) - offset)
            self.buffer.extend(view[offset:offset + count])
            offset += count
        return len(view)

    def flush(self) -> None:
        flush = getattr(self.target, "flush", None)
        if flush is not None:
            flush()

    def _emit(self, plaintext: bytes, *, final: bool) -> None:
        _check_stop(self.should_stop)
        ciphertext = self.aes.encrypt(
            _nonce(self.nonce_prefix, self.block_index, final), plaintext, self.aad
        )
        _write_all(self.target, len(ciphertext).to_bytes(4, "big"))
        _write_all(self.target, ciphertext)
        self.block_index += 1

    def finish(self) -> None:
        if self.finished:
            return
        self._emit(bytes(self.buffer), final=True)
        self.buffer.clear()
        self.finished = True


def _entry_chunks(source: Path | bytes, chunk_size: int) -> Iterable[bytes]:
    if isinstance(source, bytes):
        view = memoryview(source)
        for offset in range(0, len(view), chunk_size):
            yield bytes(view[offset:offset + chunk_size])
        return
    with Path(source).open("rb") as file_obj:
        while block := file_obj.read(chunk_size):
            yield block


def _copy_entry(
    archive: zipfile.ZipFile,
    name: str,
    source: Path | bytes,
    chunk_size: int,
    should_stop: Callable[[], bool],
) -> dict[str, Any]:
    info = zipfile.ZipInfo(name)
    info.compress_type = zipfile.ZIP_STORED if name == "db.dump" else zipfile.ZIP_DEFLATED
    digest = hashlib.sha256()
    size = 0
    with archive.open(info, "w", force_zip64=True) as entry_file:
        for block in _entry_chunks(source, chunk_size):
            _check_stop(should_stop)
            entry_file.write(block)
            digest.update(block)
            size += len(block)
    return {"path": name, "size": size, "sha256": digest.hexdigest()}


def write_backup(
    target: BinaryIO,
    password: str | None,
    header: dict[str, str],
    manifest: dict[str, Any],
    entries: Iterable[tuple[str, Path | bytes]],
    *,
    should_stop: Callable[[], bool] = lambda: False,
    chunk_size: int = 1048576,
) -> dict[str, Any]:
    """Write an encrypted or plain, non-seekable Marathon backup stream."""
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    if chunk_size > 0xFFFFFFFF - _TAG_SIZE:
        raise ValueError("chunk_size is too large")

    encrypted = password is not None and password != ""
    archive_target = target
    encrypted_writer: _EncryptedWriter | None = None
    if encrypted:
        salt = secrets.token_bytes(_SALT_SIZE)
        nonce_prefix = secrets.token_bytes(_NONCE_PREFIX_SIZE)
        complete_header: dict[str, Any] = {
            name: header[name] for name in ("version", "role", "created_at", "trigger")
        }
        complete_header.update(
            {
                "format": 1,
                "kdf": {
                    "name": "scrypt",
                    "n": _KDF_N,
                    "r": _KDF_R,
                    "p": _KDF_P,
                    "salt": base64.b64encode(salt).decode("ascii"),
                },
                "chunk_size": chunk_size,
                "nonce_prefix": base64.b64encode(nonce_prefix).decode("ascii"),
            }
        )
        header_line = json.dumps(
            complete_header, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8") + b"\n"
        aad = magic_line + header_line
        aes = AESGCM(_derive_key(password, salt))
        _write_all(target, aad)
        encrypted_writer = _EncryptedWriter(target, aes, aad, nonce_prefix, chunk_size, should_stop)
        archive_target = encrypted_writer

    file_records: list[dict[str, Any]] = []
    seen: set[str] = set()
    with zipfile.ZipFile(archive_target, mode="w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for name, source in entries:
            _validate_entry_name(name)
            if name == "manifest.json" or name in seen:
                raise ValueError(f"Doppelter Backup-Pfad: {name}")
            seen.add(name)
            file_records.append(_copy_entry(archive, name, source, chunk_size, should_stop))
        if encrypted_writer is None:
            _check_stop(should_stop)
        complete_manifest: dict[str, Any] = {
            name: manifest[name]
            for name in ("version", "schema", "role", "created_at", "trigger", "prod_root_ca")
        }
        complete_manifest.update({"format": 1, "kind": "marathon-backup", "files": sorted(file_records, key=lambda item: item["path"])})
        manifest_bytes = json.dumps(
            complete_manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        archive.writestr("manifest.json", manifest_bytes, compress_type=zipfile.ZIP_DEFLATED)
    if encrypted_writer is not None:
        encrypted_writer.finish()
    return complete_manifest


def _read_plain_header(source: BinaryIO) -> dict[str, Any]:
    try:
        position = source.tell()
        try:
            with zipfile.ZipFile(source, "r") as archive:
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"), object_pairs_hook=_unique_object)
        finally:
            source.seek(position)
        if (
            not isinstance(manifest, dict)
            or type(manifest.get("format")) is not int
            or manifest["format"] != 1
            or manifest.get("kind") != "marathon-backup"
        ):
            raise ValueError("Invalid backup manifest")
        header = {name: manifest.get(name) for name in ("version", "role", "created_at", "trigger")}
        if any(not isinstance(value, str) for value in header.values()):
            raise ValueError("Invalid backup header field")
        header.update({"format": manifest["format"], "encrypted": False})
        return header
    except Exception as exc:
        raise BackupArchiveError("Keine Marathon-Backup-Datei") from exc


def _read_prefix(source: BinaryIO, size: int) -> tuple[bytes, int | None]:
    try:
        position: int | None = source.tell()
    except (AttributeError, OSError):
        position = None
    return _read_up_to(source, size), position


def _restore_position(source: BinaryIO, position: int | None) -> None:
    if position is None:
        raise BackupArchiveError("Keine Marathon-Backup-Datei")
    source.seek(position)


def read_header(source: BinaryIO) -> dict[str, Any]:
    """Read and validate the public backup header."""
    prefix, position = _read_prefix(source, 4)
    if prefix == b"PK\x03\x04":
        _restore_position(source, position)
        return _read_plain_header(source)
    return _read_header_parts(source, prefix)[0]


def check_password(source: BinaryIO, password: str) -> dict[str, Any]:
    """Authenticate the first encrypted block, or return a plain backup header."""
    prefix, position = _read_prefix(source, 4)
    if prefix == b"PK\x03\x04":
        _restore_position(source, position)
        return _read_plain_header(source)
    header, aad = _read_header_parts(source, prefix)
    _decrypt_first_block(source, header, aad, password)
    return header


def _decrypt_stream(
    source: BinaryIO,
    target: BinaryIO,
    header: dict[str, Any],
    aad: bytes,
    password: str,
    should_stop: Callable[[], bool],
) -> None:
    salt = _decode_base64(header["kdf"]["salt"], _SALT_SIZE)
    nonce_prefix = _decode_base64(header["nonce_prefix"], _NONCE_PREFIX_SIZE)
    aes = AESGCM(_derive_key(password, salt))
    block_index = 0
    first_block = True
    prefix_bytes = _read_up_to(source, 4)
    if not prefix_bytes:
        raise BackupArchiveError("Backup ist unvollständig")

    while True:
        _check_stop(should_stop)
        if len(prefix_bytes) != 4:
            raise BackupArchiveError("Backup ist unvollständig")
        length = int.from_bytes(prefix_bytes, "big")
        if length > header["chunk_size"] + _TAG_SIZE:
            raise BackupArchiveError("Backup ist beschädigt")
        ciphertext = _read_up_to(source, length)
        if len(ciphertext) != length:
            raise BackupArchiveError("Backup ist unvollständig")
        next_prefix = _read_up_to(source, 4)
        final = not next_prefix

        try:
            plaintext = aes.decrypt(_nonce(nonce_prefix, block_index, final), ciphertext, aad)
        except InvalidTag as exc:
            if next_prefix:
                try:
                    aes.decrypt(_nonce(nonce_prefix, block_index, True), ciphertext, aad)
                except InvalidTag:
                    message = "Passwort falsch oder Backup beschädigt" if first_block else "Backup ist beschädigt"
                    raise BackupArchiveError(message) from exc
                raise BackupArchiveError("Backup ist beschädigt") from exc
            try:
                aes.decrypt(_nonce(nonce_prefix, block_index, False), ciphertext, aad)
            except InvalidTag:
                message = "Passwort falsch oder Backup beschädigt" if first_block else "Backup ist beschädigt"
                raise BackupArchiveError(message) from exc
            raise BackupArchiveError("Backup ist unvollständig") from exc

        _write_all(target, plaintext)
        if final:
            return
        block_index += 1
        if block_index > _MAX_BLOCK_INDEX:
            raise BackupArchiveError("Backup ist beschädigt")
        first_block = False
        prefix_bytes = next_prefix


def _validate_manifest(
    archive: zipfile.ZipFile,
    header: dict[str, Any],
    should_stop: Callable[[], bool],
) -> tuple[dict[str, Any], list[zipfile.ZipInfo]]:
    infos = archive.infolist()
    names: set[str] = set()
    for info in infos:
        _validate_archive_name(info.filename)
        if info.filename in names:
            raise BackupArchiveError(f"Backup ist beschädigt: {info.filename}")
        names.add(info.filename)
    if not infos or infos[-1].filename != "manifest.json" or "manifest.json" not in names:
        raise BackupArchiveError("Backup ist beschädigt: manifest.json")

    try:
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"), object_pairs_hook=_unique_object)
    except Exception as exc:
        raise BackupArchiveError("Backup ist beschädigt: manifest.json") from exc
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("format")) is not int
        or manifest["format"] != 1
        or manifest.get("kind") != "marathon-backup"
        or not isinstance(manifest.get("files"), list)
    ):
        raise BackupArchiveError("Backup ist beschädigt: manifest.json")
    for name in ("version", "schema", "role", "created_at", "trigger"):
        if not isinstance(manifest.get(name), str):
            raise BackupArchiveError("Backup ist beschädigt: manifest.json")
    if manifest.get("prod_root_ca") is not None and not isinstance(manifest.get("prod_root_ca"), str):
        raise BackupArchiveError("Backup ist beschädigt: manifest.json")
    if any(manifest.get(name) != header.get(name) for name in ("version", "role", "created_at", "trigger")):
        raise BackupArchiveError("Backup ist beschädigt: manifest.json")

    records: dict[str, dict[str, Any]] = {}
    ordered_paths: list[str] = []
    for item in manifest["files"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise BackupArchiveError("Backup ist beschädigt: manifest.json")
        path = item["path"]
        try:
            _validate_entry_name(path)
        except ValueError as exc:
            raise BackupArchiveError(f"Backup ist beschädigt: {path}") from exc
        if path == "manifest.json" or path in records:
            raise BackupArchiveError(f"Backup ist beschädigt: {path}")
        size = item.get("size")
        digest = item.get("sha256")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise BackupArchiveError(f"Backup ist beschädigt: {path}")
        if not isinstance(digest, str) or len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise BackupArchiveError(f"Backup ist beschädigt: {path}")
        records[path] = item
        ordered_paths.append(path)
    if ordered_paths != sorted(ordered_paths):
        raise BackupArchiveError("Backup ist beschädigt: manifest.json")

    actual_names = names - {"manifest.json"}
    if set(records) != actual_names:
        unmatched = sorted(actual_names.symmetric_difference(records))
        raise BackupArchiveError(f"Backup ist beschädigt: {unmatched[0] if unmatched else 'manifest.json'}")

    for info in infos[:-1]:
        _check_stop(should_stop)
        record = records[info.filename]
        if info.file_size != record["size"]:
            raise BackupArchiveError(f"Backup ist beschädigt: {info.filename}")
        digest = hashlib.sha256()
        size = 0
        try:
            with archive.open(info, "r") as entry_file:
                while True:
                    _check_stop(should_stop)
                    block = entry_file.read(1048576)
                    if not block:
                        break
                    digest.update(block)
                    size += len(block)
        except BackupStopped:
            raise
        except Exception as exc:
            raise BackupArchiveError(f"Backup ist beschädigt: {info.filename}") from exc
        if size != record["size"] or digest.hexdigest() != record["sha256"]:
            raise BackupArchiveError(f"Backup ist beschädigt: {info.filename}")
    return manifest, infos


def _safe_target_path(target_dir: Path, name: str) -> Path:
    root = target_dir.resolve()
    path = target_dir.joinpath(*PurePosixPath(name).parts)
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise BackupArchiveError(f"Backup ist beschädigt: {name}")
    return path


def _extract_verified(
    archive: zipfile.ZipFile,
    infos: list[zipfile.ZipInfo],
    target_dir: Path,
    should_stop: Callable[[], bool],
) -> None:
    for info in infos:
        destination = _safe_target_path(target_dir, info.filename)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if _safe_target_path(target_dir, info.filename) != destination:
            raise BackupArchiveError(f"Backup ist beschädigt: {info.filename}")
        try:
            with archive.open(info, "r") as source, destination.open("wb") as target:
                while True:
                    _check_stop(should_stop)
                    block = source.read(1048576)
                    if not block:
                        break
                    target.write(block)
        except BackupStopped:
            raise
        except Exception as exc:
            raise BackupArchiveError(f"Backup ist beschädigt: {info.filename}") from exc


def extract_backup(
    source: BinaryIO,
    password: str | None,
    target_dir: Path,
    *,
    should_stop: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """Verify and extract an encrypted or plain backup into the target directory."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    prefix, position = _read_prefix(source, 4)
    if prefix == b"PK\x03\x04":
        _restore_position(source, position)
        header = _read_plain_header(source)
        try:
            with zipfile.ZipFile(source, "r") as archive:
                manifest, infos = _validate_manifest(archive, header, should_stop)
                _extract_verified(archive, infos, target_dir, should_stop)
                return manifest
        except BackupArchiveError:
            raise
        except BackupStopped:
            raise
        except Exception as exc:
            raise BackupArchiveError("Backup ist beschädigt") from exc

    header, aad = _read_header_parts(source, prefix)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w+b", prefix=".marathon-backup-", suffix=".zip", dir=target_dir, delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            _decrypt_stream(source, temporary_file, header, aad, password, should_stop)
        try:
            with zipfile.ZipFile(temporary_path, "r") as archive:
                manifest, infos = _validate_manifest(archive, header, should_stop)
                _extract_verified(archive, infos, target_dir, should_stop)
                return manifest
        except BackupArchiveError:
            raise
        except BackupStopped:
            raise
        except Exception as exc:
            raise BackupArchiveError("Backup ist beschädigt") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
