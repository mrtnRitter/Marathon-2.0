import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from marathon.backup_archive import (
    BackupArchiveError,
    BackupStopped,
    check_password,
    extract_backup,
    magic_line,
    read_header,
    write_backup,
)


PASSWORD = "a sufficiently long backup password"
HEADER = {
    "version": "2.3.4",
    "role": "dev",
    "created_at": "2026-12-05T10:11:12Z",
    "trigger": "manual",
}
class _NonSeekableBuffer:
    def __init__(self):
        self.data = bytearray()

    def write(self, data):
        self.data.extend(data)
        return len(data)

    def flush(self):
        return None

    def getvalue(self):
        return bytes(self.data)


MANIFEST = {
    "version": "2.3.4",
    "schema": "0001_initial",
    "role": "dev",
    "created_at": "2026-12-05T10:11:12Z",
    "trigger": "manual",
    "prod_root_ca": None,
}


def _archive(tmp_path, *, chunk_size=1024):
    source_file = tmp_path / "source.bin"
    source_file.write_bytes(bytes(range(256)) * 32)
    entries = [
        ("db.dump", source_file),
        ("settings.json", b'{"enabled":true}\n'),
        ("files/cert/root.crt", b"certificate" * 400),
    ]
    output = _NonSeekableBuffer()
    manifest = write_backup(
        output, PASSWORD, {**HEADER, "password": PASSWORD, "key": "not-a-secret-key"},
        MANIFEST, entries, chunk_size=chunk_size
    )
    return output.getvalue(), manifest, {name: path.read_bytes() if isinstance(path, Path) else path for name, path in entries}


def _block_ranges(data):
    header_start = len(magic_line)
    header_end = data.index(b"\n", header_start) + 1
    offset = header_end
    ranges = []
    while offset < len(data):
        start = offset
        length = int.from_bytes(data[offset:offset + 4], "big")
        offset += 4
        end = offset + length
        ranges.append((start, offset, end))
        offset = end
    assert offset == len(data)
    return header_start, header_end, ranges


def test_round_trip_streams_file_and_bytes_and_builds_manifest(tmp_path):
    data, manifest, originals = _archive(tmp_path)
    assert len(_block_ranges(data)[2]) > 2
    assert manifest["format"] == 1
    assert manifest["kind"] == "marathon-backup"
    assert [item["path"] for item in manifest["files"]] == sorted(originals)
    for item in manifest["files"]:
        content = originals[item["path"]]
        assert item["size"] == len(content)
        assert item["sha256"] == hashlib.sha256(content).hexdigest()

    clear = tmp_path / "restored"
    returned_manifest = extract_backup(io.BytesIO(data), PASSWORD, clear)
    assert returned_manifest == manifest
    restored = {p.relative_to(clear).as_posix(): p.read_bytes() for p in clear.rglob("*") if p.is_file()}
    assert {name: restored[name] for name in originals} == originals
    assert json.loads(restored["manifest.json"]) == manifest

    header = read_header(io.BytesIO(data))
    assert header["format"] == 1
    assert "password" not in header and "key" not in header
    assert header["kdf"]["name"] == "scrypt"
    assert len(base64.b64decode(header["kdf"]["salt"])) == 16
    assert len(base64.b64decode(header["nonce_prefix"])) == 7
    key = Scrypt(salt=base64.b64decode(header["kdf"]["salt"]), length=32, n=32768, r=8, p=1).derive(PASSWORD.encode())
    assert key not in data[:_block_ranges(data)[1]]
    assert b"sufficiently long backup password" not in data[:_block_ranges(data)[1]]
    assert PASSWORD.encode() not in data[:_block_ranges(data)[1]]
    assert check_password(io.BytesIO(data), PASSWORD) == header


def test_wrong_password_fails_password_check_and_extraction(tmp_path):
    data, _, _ = _archive(tmp_path)
    with pytest.raises(BackupArchiveError, match="^Passwort falsch oder Backup beschädigt$"):
        check_password(io.BytesIO(data), "wrong password")
    with pytest.raises(BackupArchiveError, match="^Passwort falsch oder Backup beschädigt$"):
        extract_backup(io.BytesIO(data), "wrong password", tmp_path / "restore")


def test_missing_final_block_is_incomplete(tmp_path):
    data, _, _ = _archive(tmp_path)
    _, _, blocks = _block_ranges(data)
    truncated = data[:blocks[-1][0]]
    with pytest.raises(BackupArchiveError, match="^Backup ist unvollständig$"):
        extract_backup(io.BytesIO(truncated), PASSWORD, tmp_path / "restore")


def test_changed_second_block_is_damaged(tmp_path):
    data, _, _ = _archive(tmp_path)
    blocks = _block_ranges(data)[2]
    changed = bytearray(data)
    changed[blocks[1][1]] ^= 1
    with pytest.raises(BackupArchiveError, match="^Backup ist beschädigt$"):
        extract_backup(io.BytesIO(changed), PASSWORD, tmp_path / "restore")


def test_valid_but_changed_header_fails_first_block_authentication(tmp_path):
    data, _, _ = _archive(tmp_path)
    header_start, header_end, _ = _block_ranges(data)
    changed = bytearray(data)
    header = json.loads(data[header_start:header_end])
    header["version"] = "9.9.9"
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    changed = bytearray(data[:header_start] + encoded + data[header_end:])
    with pytest.raises(BackupArchiveError, match="^Passwort falsch oder Backup beschädigt$"):
        check_password(io.BytesIO(changed), PASSWORD)


def test_wrong_magic_and_invalid_header_are_rejected(tmp_path):
    data, _, _ = _archive(tmp_path)
    with pytest.raises(BackupArchiveError, match="^Keine Marathon-Backup-Datei$"):
        read_header(io.BytesIO(b"NOT A BACKUP\n" + data[len(magic_line):]))
    invalid = magic_line + b"not json\n"
    with pytest.raises(BackupArchiveError, match="^Keine Marathon-Backup-Datei$"):
        read_header(io.BytesIO(invalid))


def test_data_after_last_block_is_damaged(tmp_path):
    data, _, _ = _archive(tmp_path)
    with pytest.raises(BackupArchiveError, match="^Backup ist beschädigt$"):
        extract_backup(io.BytesIO(data + b"extra"), PASSWORD, tmp_path / "restore")


def test_writer_can_be_stopped_between_blocks(tmp_path):
    data = io.BytesIO()
    source = tmp_path / "large.bin"
    source.write_bytes(b"x" * 4096)
    with pytest.raises(BackupStopped):
        write_backup(data, PASSWORD, HEADER, MANIFEST, [("db.dump", source)], should_stop=lambda: True, chunk_size=1024)


def test_stopped_extraction_removes_temporary_archive(tmp_path):
    data, _, _ = _archive(tmp_path)
    target = tmp_path / "restore"
    calls = 0

    def should_stop():
        nonlocal calls
        calls += 1
        return calls >= 2

    with pytest.raises(BackupStopped):
        extract_backup(io.BytesIO(data), PASSWORD, target, should_stop=should_stop)
    assert list(target.iterdir()) == []


def test_writer_rejects_unsafe_entry_name(tmp_path):
    with pytest.raises(ValueError):
        write_backup(io.BytesIO(), PASSWORD, HEADER, MANIFEST, [("files/../secret", b"bad")])


def test_oversized_block_length_is_damaged(tmp_path):
    data, _, _ = _archive(tmp_path)
    header_end = _block_ranges(data)[1]
    changed = bytearray(data)
    changed[header_end:header_end + 4] = (1024 + 16 + 1).to_bytes(4, "big")
    with pytest.raises(BackupArchiveError, match="^Backup ist beschädigt$"):
        extract_backup(io.BytesIO(changed), PASSWORD, tmp_path / "restore")


def test_data_after_single_final_block_is_damaged(tmp_path):
    data, _, _ = _archive(tmp_path, chunk_size=65536)
    assert len(_block_ranges(data)[2]) == 1
    with pytest.raises(BackupArchiveError, match="^Backup ist beschädigt$"):
        extract_backup(io.BytesIO(data + b"x"), PASSWORD, tmp_path / "restore")


# Unencrypted archive contract tests
def test_unencrypted_backup_is_a_zip_with_manifest_header_and_verified_entries(tmp_path):
    output = _NonSeekableBuffer()
    originals = {
        "db.dump": b"database contents",
        "settings.json": b'{"enabled":true}',
        "files/cert/root.crt": b"certificate data",
    }
    manifest = write_backup(output, None, HEADER, MANIFEST, list(originals.items()), chunk_size=5)
    data = output.getvalue()
    assert data.startswith(b"PK\x03\x04")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert set(archive.namelist()) == {*originals, "manifest.json"}
        assert json.loads(archive.read("manifest.json")) == manifest
        assert {name: archive.read(name) for name in originals} == originals

    header = read_header(io.BytesIO(data))
    assert header == {
        "encrypted": False, "format": 1, "version": HEADER["version"],
        "role": HEADER["role"], "created_at": HEADER["created_at"],
        "trigger": HEADER["trigger"],
    }
    assert check_password(io.BytesIO(data), "any ignored password") == header

    target = tmp_path / "restored"
    assert extract_backup(io.BytesIO(data), "also ignored", target) == manifest
    for name, content in originals.items():
        assert hashlib.sha256((target / name).read_bytes()).digest() == hashlib.sha256(content).digest()


def test_unencrypted_zip_without_valid_backup_manifest_is_rejected(tmp_path):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("manifest.json", b'{"format":1,"kind":"not-marathon"}')
    with pytest.raises(BackupArchiveError, match="^Keine Marathon-Backup-Datei$"):
        read_header(io.BytesIO(data.getvalue()))


def test_unencrypted_archive_detects_changed_entry_digest(tmp_path):
    output = _NonSeekableBuffer()
    manifest = write_backup(output, "", HEADER, MANIFEST, [("db.dump", b"original")])
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(output.getvalue())) as source, zipfile.ZipFile(changed, "w") as target:
        for name in source.namelist():
            target.writestr(name, b"changed" if name == "db.dump" else source.read(name))
    with pytest.raises(BackupArchiveError, match="^Backup ist beschädigt: db.dump$"):
        extract_backup(io.BytesIO(changed.getvalue()), "ignored", tmp_path / "restored")


def test_unencrypted_writer_can_be_stopped_between_blocks():
    calls = 0

    def should_stop():
        nonlocal calls
        calls += 1
        return calls > 1

    with pytest.raises(BackupStopped):
        write_backup(_NonSeekableBuffer(), None, HEADER, MANIFEST, [("db.dump", b"x" * 100)],
                     should_stop=should_stop, chunk_size=10)
