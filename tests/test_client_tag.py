import json
import struct
from pathlib import Path

import pytest

from marathon.common.client_tag import (
    ClientTagError,
    build_tag,
    max_tag_bytes,
    read_tag,
    tag_magic,
    tagged_client,
)


def make_pe(pe32_plus: bool, *, signed: bool = False) -> tuple[bytes, int, int, int]:
    pe_offset = 0x80
    optional_size = 0xF0 if pe32_plus else 0xE0
    optional_offset = pe_offset + 4 + 20
    security_directory_offset = optional_offset + (112 if pe32_plus else 96) + 4 * 8
    data = bytearray(optional_offset + optional_size)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe_offset)
    data[pe_offset:pe_offset + 4] = b"PE\0\0"
    struct.pack_into("<H", data, pe_offset + 20, optional_size)
    struct.pack_into("<H", data, optional_offset, 0x20B if pe32_plus else 0x10B)
    number_offset = optional_offset + (108 if pe32_plus else 92)
    struct.pack_into("<I", data, number_offset, 16)

    cert_offset = len(data)
    if signed:
        cert_offset = 0x300
        data.extend(b"\0" * (cert_offset - len(data)))
        data.extend(struct.pack("<IHH", 13, 0x0200, 0x0002) + b"12345")
        data.extend(b"\0" * 3)
        struct.pack_into("<II", data, security_directory_offset, cert_offset, 16)
    else:
        data.extend(b"worker-client-payload")
    return bytes(data), security_directory_offset, cert_offset, optional_offset


def expected_block(server_url: str, root_ca_pem: str) -> bytes:
    payload = json.dumps(
        {"server_url": server_url, "root_ca_pem": root_ca_pem},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    block = tag_magic + struct.pack(">I", len(payload)) + payload
    return block + b"\0" * (-len(block) % 8)


def read_stream(path: Path, tag: bytes, chunk_size: int = 7) -> tuple[int, bytes]:
    size, chunks = tagged_client(path, tag, chunk_size=chunk_size)
    return size, b"".join(chunks)


@pytest.mark.parametrize("pe32_plus", [False, True])
def test_unsigned_client_appends_tag_and_reads_values(tmp_path, pe32_plus):
    original, _, _, _ = make_pe(pe32_plus)
    path = tmp_path / "client.exe"
    path.write_bytes(original)
    server_url, root_ca_pem = "https://example.test/worker", "-----BEGIN CERTIFICATE-----\né\n-----END CERTIFICATE-----"
    tag = build_tag(server_url, root_ca_pem)

    size, result = read_stream(path, tag)

    assert result == original + expected_block(server_url, root_ca_pem)
    assert size == len(result)
    tagged_path = tmp_path / "tagged.exe"
    tagged_path.write_bytes(result)
    assert read_tag(tagged_path) == {"server_url": server_url, "root_ca_pem": root_ca_pem}
    assert b"MEI\x0c\x0b\x0a\x0b\x0e" not in tag


@pytest.mark.parametrize("pe32_plus", [False, True])
def test_signed_client_changes_only_security_size_and_last_certificate_length(tmp_path, pe32_plus):
    original, security_offset, cert_offset, _ = make_pe(pe32_plus, signed=True)
    path = tmp_path / "signed.exe"
    path.write_bytes(original)
    tag = build_tag("https://worker.example", "root certificate")
    block = expected_block("https://worker.example", "root certificate")

    size, result = read_stream(path, tag)

    expected = bytearray(original)
    struct.pack_into("<I", expected, security_offset + 4, 16 + len(block))
    struct.pack_into("<I", expected, cert_offset, 16 + len(block))
    expected.extend(block)
    assert result == bytes(expected)
    assert size == len(result)
    assert result[security_offset:security_offset + 4] == original[security_offset:security_offset + 4]


def test_invalid_pe_reports_contract_error(tmp_path):
    path = tmp_path / "not-pe.exe"
    path.write_bytes(b"not a PE file")
    with pytest.raises(ClientTagError, match="^Worker-Client lässt sich nicht kennzeichnen: keine Windows-Programmdatei$"):
        tagged_client(path, b"tag")


def test_signature_not_at_eof_reports_contract_error(tmp_path):
    original, _, _, _ = make_pe(True, signed=True)
    path = tmp_path / "trailing.exe"
    path.write_bytes(original + b"trailing")
    with pytest.raises(ClientTagError, match="^Worker-Client lässt sich nicht kennzeichnen: Signatur steht nicht am Dateiende$"):
        tagged_client(path, b"tag")


def test_already_tagged_client_reports_contract_error(tmp_path):
    original, _, _, _ = make_pe(False)
    path = tmp_path / "tagged.exe"
    tag = build_tag("https://worker.example", "root")
    path.write_bytes(original + expected_block("https://worker.example", "root"))
    assert read_tag(path) == {"server_url": "https://worker.example", "root_ca_pem": "root"}
    with pytest.raises(ClientTagError, match="^Worker-Client lässt sich nicht kennzeichnen: bereits gekennzeichnet$"):
        tagged_client(path, tag)


@pytest.mark.parametrize("contents", [
    b"ordinary bytes",
    tag_magic + b"\0\0",
    tag_magic + struct.pack(">I", 1) + b"{" + b"\0" * 3,
])
def test_read_tag_returns_none_for_missing_truncated_or_invalid_tag(tmp_path, contents):
    path = tmp_path / "untagged.bin"
    path.write_bytes(contents)
    assert read_tag(path) is None


def test_tag_too_large_raises_value_error():
    with pytest.raises(ValueError, match="^Serverdaten zu groß für den Worker-Client$"):
        build_tag("https://worker.example", "x" * max_tag_bytes)


def test_tag_block_is_eight_byte_aligned():
    tag = build_tag("https://worker.example", "root")
    assert len(tag) <= max_tag_bytes
    assert len(tag) % 8 == 0
    assert b"MEI\x0c\x0b\x0a\x0b\x0e" not in tag
