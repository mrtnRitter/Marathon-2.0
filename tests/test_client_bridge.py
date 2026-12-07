import http.client
import socket
import time

import pytest

from marathon.common.local_bridge import local_bridge_port, origin_of
from marathon.client.bridge import LocalBridge


@pytest.fixture
def bridge():
    instance = LocalBridge(
        "https://Marathon.example",
        lambda: {"worker_id": "wrk_123", "presence_token": "presence-secret"},
        port=0,
    )
    assert instance.start()
    try:
        yield instance
    finally:
        instance.stop()


def request(bridge, method="GET", path="/presence", headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", bridge.port, timeout=2)
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("HTTPS://Example.COM:443/path", "https://example.com"),
        ("http://EXAMPLE.com:80", "http://example.com"),
        ("https://Example.com:8443/path", "https://example.com:8443"),
        ("http://127.0.0.1:47125", "http://127.0.0.1:47125"),
        ("https://[::1]:443/path", "https://[::1]"),
    ],
)
def test_origin_of_normalizes_origin(url, expected):
    assert origin_of(url) == expected


@pytest.mark.parametrize("url", ["", "/relative", "ftp://example.com", "https://", "https://example.com:bad"])
def test_origin_of_rejects_invalid_urls(url):
    with pytest.raises(ValueError):
        origin_of(url)


def test_local_bridge_returns_presence_with_cors(bridge):
    status, headers, body = request(bridge, headers={"Origin": "https://marathon.example"})
    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == "https://marathon.example"
    assert headers["Vary"] == "Origin"
    assert headers["Cache-Control"] == "no-store"
    assert body == b'{"worker_id": "wrk_123", "presence_token": "presence-secret"}'
    assert "Access-Control-Allow-Private-Network" not in headers
    assert "Access-Control-Allow-Credentials" not in headers


@pytest.mark.parametrize("origin", [None, "https://other.example"])
def test_invalid_or_missing_origin_is_forbidden_without_cors(bridge, origin):
    headers = {} if origin is None else {"Origin": origin}
    status, response_headers, body = request(bridge, headers=headers)
    assert status == 403
    assert b'"detail": "Origin nicht erlaubt"' in body
    assert not any(name.lower().startswith("access-control-") for name in response_headers)


def test_https_default_port_matches_server_url():
    instance = LocalBridge(
        "https://Marathon.example:443/",
        lambda: {"worker_id": "wrk_123", "presence_token": "token"},
        port=0,
    )
    assert instance.start()
    try:
        status, headers, _ = request(instance, headers={"Origin": "https://marathon.example"})
        assert status == 200
        assert headers["Access-Control-Allow-Origin"] == "https://marathon.example"
    finally:
        instance.stop()


def test_query_string_does_not_change_presence_path(bridge):
    status, _, body = request(bridge, path="/presence?source=browser", headers={"Origin": "https://marathon.example"})
    assert status == 200
    assert b"presence-secret" in body


def test_localhost_host_header_is_allowed(bridge):
    status, _, _ = request(bridge, headers={"Origin": "https://marathon.example", "Host": f"localhost:{bridge.port}"})
    assert status == 200


def test_options_presence_returns_preflight_headers(bridge):
    status, headers, body = request(bridge, "OPTIONS", headers={"Origin": "https://marathon.example"})
    assert status == 204
    assert body == b""
    assert headers["Access-Control-Allow-Origin"] == "https://marathon.example"
    assert headers["Access-Control-Allow-Methods"] == "GET"
    assert headers["Access-Control-Max-Age"] == "600"
    assert headers["Vary"] == "Origin"
    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("presence_fn", [lambda: None, lambda: (_ for _ in ()).throw(RuntimeError("not ready"))])
def test_missing_or_failing_presence_returns_503_with_cors(presence_fn):
    instance = LocalBridge("https://marathon.example", presence_fn, port=0)
    assert instance.start()
    try:
        status, headers, body = request(instance, headers={"Origin": "https://marathon.example"})
        assert status == 503
        assert b'"detail": "Client noch nicht angemeldet"' in body
        assert headers["Access-Control-Allow-Origin"] == "https://marathon.example"
    finally:
        instance.stop()


@pytest.mark.parametrize(("method", "path"), [("GET", "/other"), ("POST", "/presence"), ("BREW", "/presence")])
def test_other_paths_and_methods_are_not_found(bridge, method, path):
    status, _, _ = request(bridge, method, path, {"Origin": "https://marathon.example"})
    assert status == 404


def test_unexpected_host_is_forbidden(bridge):
    status, headers, _ = request(
        bridge,
        headers={"Origin": "https://marathon.example", "Host": f"evil.example:{bridge.port}"},
    )
    assert status == 403
    assert "Access-Control-Allow-Origin" not in headers


def test_port_in_use_makes_start_return_false():
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        instance = LocalBridge("https://marathon.example", lambda: None, port=port)
        assert instance.start() is False
        instance.stop()


def test_stop_returns_promptly_with_idle_open_connection(bridge):
    connection = socket.create_connection(("127.0.0.1", bridge.port), timeout=1)
    try:
        started = time.monotonic()
        bridge.stop(timeout_s=1.5)
        assert time.monotonic() - started < 2
    finally:
        connection.close()


def test_stop_before_start_is_allowed():
    instance = LocalBridge("https://marathon.example", lambda: None, port=0)
    instance.stop()
    instance.stop()


def test_default_port_constant():
    assert local_bridge_port == 47125


def test_origin_with_path_is_forbidden_without_cors(bridge):
    status, headers, _ = request(
        bridge, headers={"Origin": "https://marathon.example/path"}
    )
    assert status == 403
    assert not any(name.lower().startswith("access-control-") for name in headers)


def test_local_bridge_rejects_non_loopback_bind():
    with pytest.raises(ValueError, match="127.0.0.1"):
        LocalBridge("https://marathon.example", lambda: None, port=0, host="0.0.0.0")
