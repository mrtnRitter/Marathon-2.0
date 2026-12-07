# IMPORTS
import json
import logging
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import urlsplit

from marathon.common.local_bridge import local_bridge_port, origin_of


# CONFIG
main_log = logging.getLogger(__name__)


# FUNC
class _BridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    block_on_close = False

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _BridgeHandler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, format, *args):
        pass

    def do_OPTIONS(self):
        if not self._authorize():
            return
        if self._path() != "/presence":
            self._not_found(cors=True)
            return
        self.send_response(204)
        self._cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        if not self._authorize():
            return
        if self._path() != "/presence":
            self._not_found(cors=True)
            return

        try:
            presence = self.server.bridge.presence_fn()
            if presence is None:
                raise ValueError("Presence is not ready")
            payload = {
                "worker_id": presence["worker_id"],
                "presence_token": presence["presence_token"],
            }
        except Exception:
            self._send_json(503, {"detail": "Client noch nicht angemeldet"}, cors=True)
            return
        self._send_json(200, payload, cors=True)

    def do_HEAD(self):
        self._handle_not_found()

    def do_POST(self):
        self._handle_not_found()

    def do_PUT(self):
        self._handle_not_found()

    def do_PATCH(self):
        self._handle_not_found()

    def do_DELETE(self):
        self._handle_not_found()

    def do_TRACE(self):
        self._handle_not_found()

    def do_CONNECT(self):
        self._handle_not_found()

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self._handle_not_found
        raise AttributeError(name)

    def _path(self) -> str:
        return self.path.partition("?")[0]

    def _authorize(self) -> bool:
        bridge = self.server.bridge
        expected_hosts = {f"127.0.0.1:{bridge.port}", f"localhost:{bridge.port}"}
        if self.headers.get("Host") not in expected_hosts:
            self._send_json(403, {"detail": "Origin nicht erlaubt"})
            return False

        origin = self.headers.get("Origin")
        try:
            parsed_origin = urlsplit(origin) if origin is not None else None
            allowed = (
                parsed_origin is not None
                and not parsed_origin.path
                and not parsed_origin.query
                and not parsed_origin.fragment
                and origin_of(origin) == bridge.server_origin
            )
        except ValueError:
            allowed = False
        if not allowed:
            self._send_json(403, {"detail": "Origin nicht erlaubt"})
            return False

        self._request_origin = origin
        return True

    def _cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", self._request_origin)
        self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, status: int, payload: dict[str, str], cors: bool = False):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if cors:
            self._cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _not_found(self, cors: bool = False):
        self._send_json(404, {"detail": "Not Found"}, cors=cors)

    def _handle_not_found(self):
        if self._authorize():
            self._not_found(cors=True)


# MAIN
class LocalBridge:
    """Serve the logged-in worker presence to the matching web origin."""

    def __init__(
        self,
        server_url: str,
        presence_fn: Callable[[], dict[str, str] | None],
        port: int = local_bridge_port,
        host: str = "127.0.0.1",
    ):
        if host != "127.0.0.1":
            raise ValueError("LocalBridge must bind to 127.0.0.1")
        self.server_origin = origin_of(server_url)
        self.presence_fn = presence_fn
        self._server = _BridgeHTTPServer((host, port), _BridgeHandler, bind_and_activate=False)
        self._server.bridge = self
        self._thread = None
        self._lock = threading.Lock()
        self._started = False
        self._closed = False

    @property
    def port(self) -> int:
        """Return the bound port, or the configured port before binding."""
        return int(self._server.server_address[1])

    def start(self) -> bool:
        """Bind the configured port and start the daemon server thread."""
        with self._lock:
            if self._closed or self._started:
                return False
            try:
                self._server.server_bind()
                self._server.server_activate()
            except OSError as error:
                self._closed = True
                self._server.server_close()
                main_log.warning(
                    "Loopback-Bridge-Port %s ist belegt; Worker-Client arbeitet ohne Bridge weiter: %s",
                    self._server.server_address[1],
                    error,
                )
                return False

            self._started = True
            self._thread = threading.Thread(
                target=self._server.serve_forever,
                name="marathon-client-bridge",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout_s: float = 2.0) -> None:
        """Stop the server without waiting indefinitely for request threads."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            started = self._started
            server = self._server

        if started:
            shutdown_thread = threading.Thread(target=server.shutdown, daemon=True)
            shutdown_thread.start()
            shutdown_thread.join(max(0.0, timeout_s))
        server.server_close()
