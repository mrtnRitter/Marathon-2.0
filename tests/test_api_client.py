"""Tests for public client downloads and authenticated worker tools."""

import asyncio
import json
import struct

import pytest
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect, Request

from marathon.common.client_tag import build_tag, read_tag
from marathon.server import client_tools, config
from marathon.server.api import client as client_api
from marathon.server.app import create_app
from marathon.server.config import EngineConfig
from marathon.server.proxy import proxy_settings


@pytest.fixture
def api_client(db_engine, tmp_path, monkeypatch):
    """Provide an app and isolated client package and tool directories."""
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    package_dir = tmp_path / "client"
    package_dir.mkdir()
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    monkeypatch.setattr(config, "client_package_dir", package_dir, raising=False)
    monkeypatch.setattr(client_tools, "tools_root", tools_dir)
    app = create_app(
        static_dir=static_dir,
        engine=db_engine,
        worker_token="server-secret",
        engine_config=EngineConfig(poll_timeout_s=1),
    )
    with TestClient(app) as client:
        yield client, package_dir, tools_dir


def _synthetic_pe():
    dos_header = bytearray(64)
    dos_header[:2] = b"MZ"
    struct.pack_into("<I", dos_header, 0x3C, 64)
    pe_header = bytearray(24)
    pe_header[:4] = b"PE\0\0"
    struct.pack_into("<H", pe_header, 20, 224)
    optional_header = bytearray(224)
    struct.pack_into("<H", optional_header, 0, 0x10B)
    struct.pack_into("<I", optional_header, 92, 16)
    return bytes(dos_header + pe_header + optional_header)


def _install_client(package_dir, server_url="https://worker.example", content=None):
    if content is None:
        content = _synthetic_pe()
    (package_dir / "MarathonWorker.exe").write_bytes(content)
    (package_dir / "client.json").write_text(
        json.dumps({
            "version": "1.2.3", "sha256": "abc123", "server_url": server_url,
            "root_ca_sha256": "legacy-hash",
        }),
        encoding="utf-8",
    )


def _install_tool(tools_dir):
    tool_dir = tools_dir / "render-tool"
    tool_dir.mkdir()
    (tool_dir / "setup.bin").write_bytes(b"tool payload")


def test_client_is_public_and_reports_missing_package(api_client):
    client, _, _ = api_client

    response = client.get("/api/v1/client")
    assert response.status_code == 200
    assert response.json() == {
        "available": False,
        "version": None,
        "file_name": "MarathonWorker-Setup.exe",
        "detail": "Worker-Client fehlt. Er kommt mit dem nächsten Update-Paket.",
    }
    missing_download = client.get("/api/v1/client/download")
    missing_package = client.get("/api/v1/client/package")
    assert missing_download.status_code == 404
    assert missing_download.json() == {"detail": "Worker-Client fehlt. Er kommt mit dem nächsten Update-Paket."}
    assert missing_package.status_code == 404
    assert missing_package.json() == {"detail": "Worker-Client fehlt. Er kommt mit dem nächsten Update-Paket."}


def test_client_download_tags_worker_with_public_url_and_root_certificate(api_client, tmp_path, monkeypatch):
    client, package_dir, _ = api_client
    original = _synthetic_pe()
    _install_client(package_dir, server_url="https://old.example", content=original)
    root_cert = "-----BEGIN CERTIFICATE-----\nroot\n-----END CERTIFICATE-----\n"
    cert_path = tmp_path / "root.crt"
    cert_path.write_text(root_cert, encoding="utf-8")
    client.app.state.proxy_settings = proxy_settings("https://worker.example", False, [])
    client.app.state.proxy_builtin = True
    monkeypatch.setattr(config, "caddy_root_cert", cert_path)

    info = client.get("/api/v1/client")
    assert info.status_code == 200
    assert info.json() == {
        "available": True,
        "version": "1.2.3",
        "file_name": "MarathonWorker-Setup.exe",
        "detail": None,
    }
    download = client.get("/api/v1/client/download")
    assert download.status_code == 200
    expected_size = len(original) + len(build_tag("https://worker.example", root_cert))
    assert download.headers["content-length"] == str(expected_size)
    assert 'filename="MarathonWorker-Setup.exe"' in download.headers["content-disposition"]
    tagged_path = tmp_path / "tagged.exe"
    tagged_path.write_bytes(download.content)
    assert download.content.startswith(original)
    assert read_tag(tagged_path) == {
        "server_url": "https://worker.example",
        "root_ca_pem": root_cert,
    }
    assert client_api.read_client_info(package_dir) == {"version": "1.2.3", "sha256": "abc123"}


def test_client_download_closes_source_when_stream_is_aborted(api_client, monkeypatch):
    client, package_dir, _ = api_client
    _install_client(package_dir)
    source_iterators = []
    original_tagged_client = client_api.tagged_client

    class TrackedIterator:
        def __init__(self, iterator):
            self.iterator = iterator
            self.closed = False

        def __iter__(self):
            return self

        def __next__(self):
            return next(self.iterator)

        def close(self):
            self.closed = True
            self.iterator.close()

    def tracked_tagged_client(*args, **kwargs):
        size, iterator = original_tagged_client(*args, **kwargs)
        tracked = TrackedIterator(iterator)
        source_iterators.append(tracked)
        return size, tracked

    monkeypatch.setattr(client_api, "tagged_client", tracked_tagged_client)
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": "/api/v1/client/download", "raw_path": b"/api/v1/client/download",
        "query_string": b"", "headers": [], "server": ("testserver", 80),
        "client": ("testclient", 123), "root_path": "", "app": client.app,
    }
    response = client_api.download_client(Request(scope))

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.body":
            raise OSError("client disconnected")

    with pytest.raises(ClientDisconnect):
        asyncio.run(response(scope, receive, send))
    assert len(source_iterators) == 1
    assert source_iterators[0].closed


def test_client_download_without_builtin_proxy_uses_base_url_and_empty_certificate(api_client, tmp_path):
    client, package_dir, _ = api_client
    _install_client(package_dir)

    response = client.get("/api/v1/client/download")
    assert response.status_code == 200
    tagged_path = tmp_path / "tagged.exe"
    tagged_path.write_bytes(response.content)
    assert read_tag(tagged_path) == {"server_url": "http://testserver", "root_ca_pem": ""}


def test_client_reports_missing_root_certificate_and_download_is_unavailable(api_client, tmp_path, monkeypatch):
    client, package_dir, _ = api_client
    _install_client(package_dir)
    client.app.state.proxy_builtin = True
    monkeypatch.setattr(config, "caddy_root_cert", tmp_path / "missing-root.crt")
    message = "Stammzertifikat des Servers fehlt – Marathon neu starten"

    info = client.get("/api/v1/client")
    assert info.status_code == 200
    assert info.json() == {
        "available": False,
        "version": "1.2.3",
        "file_name": "MarathonWorker-Setup.exe",
        "detail": message,
    }
    download = client.get("/api/v1/client/download")
    assert download.status_code == 503
    assert download.json() == {"detail": message}


def test_client_download_rejects_non_pe_worker_with_error_detail(api_client):
    client, package_dir, _ = api_client
    _install_client(package_dir, content=b"not a Windows executable")

    response = client.get("/api/v1/client/download")
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Worker-Client lässt sich nicht kennzeichnen: keine Windows-Programmdatei"
    }


def test_client_download_maps_oversized_server_data_to_error_detail(api_client, monkeypatch):
    client, package_dir, _ = api_client
    _install_client(package_dir)

    def oversized_tag(_server_url, _root_ca_pem):
        raise ValueError("Serverdaten zu groß für den Worker-Client")

    monkeypatch.setattr(client_api, "build_tag", oversized_tag)
    response = client.get("/api/v1/client/download")

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Worker-Client lässt sich nicht kennzeichnen: Serverdaten zu groß für den Worker-Client"
    }


def test_client_package_returns_untagged_file(api_client):
    client, package_dir, _ = api_client
    original = _synthetic_pe()
    _install_client(package_dir, content=original)

    response = client.get("/api/v1/client/package")
    assert response.status_code == 200
    assert response.content == original
    assert 'filename="MarathonWorker.exe"' in response.headers["content-disposition"]


def test_worker_tools_accept_server_and_enrolled_tokens(api_client):
    client, _, tools_dir = api_client
    _install_tool(tools_dir)

    unauthorized = client.get("/api/v1/worker/tools")
    assert unauthorized.status_code == 401

    server_response = client.get(
        "/api/v1/worker/tools", headers={"Authorization": "Bearer server-secret"}
    )
    assert server_response.status_code == 200
    manifest = server_response.json()["tools"]
    assert len(manifest) == 1
    assert manifest[0]["name"] == "render-tool"
    assert manifest[0]["files"][0]["path"] == "setup.bin"

    enrolled = client.post(
        "/api/v1/worker/enroll",
        json={"hostname": "node", "platform": "windows-x86_64", "client_version": "1.2.3"},
    )
    assert enrolled.status_code == 200
    worker_token = enrolled.json()["worker_token"]
    worker_response = client.get(
        "/api/v1/worker/tools", headers={"Authorization": f"Bearer {worker_token}"}
    )
    assert worker_response.status_code == 200
    assert worker_response.json()["tools"] == manifest


def test_worker_tool_file_download_and_invalid_paths(api_client):
    client, _, tools_dir = api_client
    _install_tool(tools_dir)
    headers = {"Authorization": "Bearer server-secret"}

    response = client.get("/api/v1/worker/tools/render-tool/files/setup.bin", headers=headers)
    assert response.status_code == 200
    assert response.content == b"tool payload"
    assert response.headers["content-type"] == "application/octet-stream"

    traversal = client.get(
        "/api/v1/worker/tools/render-tool/files/%2E%2E%2Fsecret.txt", headers=headers
    )
    assert traversal.status_code == 404
    unknown = client.get(
        "/api/v1/worker/tools/unknown/files/setup.bin", headers=headers
    )
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Zusatzprogramm nicht gefunden"}
