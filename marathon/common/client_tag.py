# IMPORTS
import json
import os
import struct
from pathlib import Path
from typing import BinaryIO, Iterator


# CONFIG
tag_magic: bytes = b"MRTNTAG1"
max_tag_bytes: int = 65536
_no_pe_message = "Worker-Client lässt sich nicht kennzeichnen: keine Windows-Programmdatei"
_not_at_end_message = "Worker-Client lässt sich nicht kennzeichnen: Signatur steht nicht am Dateiende"
_bad_signature_message = "Worker-Client lässt sich nicht kennzeichnen: ungültige Signaturtabelle"


# FUNC
class ClientTagError(ValueError):
    """Raised when a worker client cannot safely receive a tag."""


def build_tag(server_url: str, root_ca_pem: str) -> bytes:
    """Build an aligned tag containing the server address and root certificate."""
    payload = json.dumps(
        {"server_url": server_url, "root_ca_pem": root_ca_pem},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    block = tag_magic + struct.pack(">I", len(payload)) + payload
    block += b"\0" * (-len(block) % 8)
    if len(block) > max_tag_bytes:
        raise ValueError("Serverdaten zu groß für den Worker-Client")
    return block


def _read_tag(handle: BinaryIO, file_size: int) -> dict[str, str] | None:
    read_size = min(file_size, max_tag_bytes)
    handle.seek(file_size - read_size)
    tail = handle.read(read_size)
    index = tail.rfind(tag_magic)
    if index < 0 or index + 12 > len(tail):
        return None

    payload_size = struct.unpack_from(">I", tail, index + len(tag_magic))[0]
    payload_start = index + 12
    payload_end = payload_start + payload_size
    block_end = index + ((12 + payload_size + 7) // 8 * 8)
    if block_end != len(tail) or block_end - index > max_tag_bytes or payload_end > block_end:
        return None
    if any(tail[payload_end:block_end]):
        return None

    try:
        value = json.loads(tail[payload_start:payload_end].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or set(value) != {"server_url", "root_ca_pem"}:
        return None
    if not all(isinstance(value[key], str) for key in ("server_url", "root_ca_pem")):
        return None
    return value


def read_tag(path: Path) -> dict[str, str] | None:
    """Read a valid tag at the end of a file, or return None if it is absent or invalid."""
    with path.open("rb") as handle:
        return _read_tag(handle, os.fstat(handle.fileno()).st_size)


def _pe_security_directory(handle: BinaryIO, file_size: int) -> tuple[int, int, int]:
    def invalid_pe() -> ClientTagError:
        return ClientTagError(_no_pe_message)

    if file_size < 64:
        raise invalid_pe()
    handle.seek(0)
    dos_header = handle.read(64)
    if len(dos_header) != 64 or dos_header[:2] != b"MZ":
        raise invalid_pe()

    pe_offset = struct.unpack_from("<I", dos_header, 0x3C)[0]
    if pe_offset + 24 > file_size:
        raise invalid_pe()
    handle.seek(pe_offset)
    headers = handle.read(24)
    if len(headers) != 24 or headers[:4] != b"PE\0\0":
        raise invalid_pe()

    optional_size = struct.unpack_from("<H", headers, 4 + 16)[0]
    optional_offset = pe_offset + 24
    if optional_size < 2 or optional_offset + optional_size > file_size:
        raise invalid_pe()
    handle.seek(optional_offset)
    optional = handle.read(optional_size)
    if len(optional) != optional_size:
        raise invalid_pe()

    magic = struct.unpack_from("<H", optional)[0]
    if magic == 0x10B:
        number_offset, directories_offset = 92, 96
    elif magic == 0x20B:
        number_offset, directories_offset = 108, 112
    else:
        raise invalid_pe()
    if optional_size < number_offset + 4 or optional_size < directories_offset + 5 * 8:
        raise invalid_pe()
    number_of_directories = struct.unpack_from("<I", optional, number_offset)[0]
    if number_of_directories < 5:
        raise invalid_pe()

    security_entry_offset = directories_offset + 4 * 8
    security_offset, security_size = struct.unpack_from("<II", optional, security_entry_offset)
    return optional_offset + security_entry_offset, security_offset, security_size


def _last_certificate_length_offset(handle: BinaryIO, offset: int, size: int, file_size: int) -> int:
    if offset + size != file_size:
        raise ClientTagError(_not_at_end_message)

    position = offset
    end = offset + size
    last_entry_offset: int | None = None
    while position < end:
        if end - position < 8:
            raise ClientTagError(_bad_signature_message)
        handle.seek(position)
        header = handle.read(8)
        if len(header) != 8:
            raise ClientTagError(_bad_signature_message)
        entry_size = struct.unpack_from("<I", header)[0]
        aligned_size = (entry_size + 7) & ~7
        if entry_size < 8 or entry_size > end - position or aligned_size > end - position:
            raise ClientTagError(_bad_signature_message)
        last_entry_offset = position
        position += aligned_size
    if position != end or last_entry_offset is None:
        raise ClientTagError(_bad_signature_message)
    return last_entry_offset


def tagged_client(path: Path, tag: bytes, chunk_size: int = 1 << 20) -> tuple[int, Iterator[bytes]]:
    """Return the tagged file size and a chunked iterator without buffering the client."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero")
    if not isinstance(tag, bytes):
        raise TypeError("tag must be bytes")

    handle = path.open("rb")
    try:
        file_size = os.fstat(handle.fileno()).st_size
        if _read_tag(handle, file_size) is not None:
            raise ClientTagError("Worker-Client lässt sich nicht kennzeichnen: bereits gekennzeichnet")

        security_size_field, security_offset, security_size = _pe_security_directory(handle, file_size)
        patches: list[tuple[int, bytes]] = []
        if security_size:
            last_entry_offset = _last_certificate_length_offset(handle, security_offset, security_size, file_size)
            new_security_size = security_size + len(tag)
            new_entry_size = security_offset + security_size + len(tag) - last_entry_offset
            if new_security_size > 0xFFFFFFFF or new_entry_size > 0xFFFFFFFF:
                raise ClientTagError(_bad_signature_message)
            patches.extend((
                (security_size_field + 4, struct.pack("<I", new_security_size)),
                (last_entry_offset, struct.pack("<I", new_entry_size)),
            ))
        total_size = file_size + len(tag)
    except BaseException:
        handle.close()
        raise

    def iter_tagged() -> Iterator[bytes]:
        try:
            handle.seek(0)
            position = 0
            while position < file_size:
                data = handle.read(min(chunk_size, file_size - position))
                if not data:
                    raise OSError("Worker-Client wurde während des Lesens verkürzt")
                chunk = bytearray(data)
                for patch_offset, patch in patches:
                    start = max(position, patch_offset)
                    end = min(position + len(chunk), patch_offset + len(patch))
                    if start < end:
                        chunk[start - position:end - position] = patch[start - patch_offset:end - patch_offset]
                yield bytes(chunk)
                position += len(data)
            for start in range(0, len(tag), chunk_size):
                yield tag[start:start + chunk_size]
        finally:
            handle.close()

    return total_size, iter_tagged()
