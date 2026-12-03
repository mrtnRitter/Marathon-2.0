from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from marathon.worker.runtime import WorkerRuntime


class WorkerTestServer:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.routes: dict[str, Callable[[dict[str, Any]], tuple[int, dict[str, Any]]]] = {}
        self.empty_poll_delay = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                request = {
                    "path": self.path,
                    "payload": payload,
                    "headers": dict(self.headers.items()),
                }
                with owner.lock:
                    owner.requests.append(request)
                route = owner.route_name(self.path)
                handler = owner.routes.get(route)
                if handler is None:
                    if route == "register":
                        status, body = 200, {"worker_id": "w", "status": "ready", "approved": True, "poll_timeout_s": 1}
                    elif route == "poll":
                        owner.empty_poll_delay.wait(0.01)
                        status, body = 200, {"jobs": [], "cancel": [], "status": "ready", "approved": True}
                    elif route == "start":
                        status, body = 200, {"ok": True}
                    else:
                        status, body = 200, {"accepted": True}
                else:
                    status, body = handler(payload)
                encoded = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, format: str, *args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    @staticmethod
    def route_name(path: str) -> str:
        if path.startswith("/api/v1/"):
            path = path[len("/api/v1"):]
        if path == "/worker/register":
            return "register"
        if path == "/worker/poll":
            return "poll"
        if path.endswith("/start"):
            return "start"
        if path.endswith("/result"):
            return "result"
        return "other"

    def matching(self, suffix: str) -> list[dict[str, Any]]:
        with self.lock:
            return [request for request in self.requests if request["path"].endswith(suffix)]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(1)


@pytest.fixture
def server() -> Any:
    instance = WorkerTestServer()
    try:
        yield instance
    finally:
        instance.close()


def wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        threading.Event().wait(0.01)
    return predicate()


def start_runtime(
    server: WorkerTestServer,
    run_module: Callable[..., Any] | None = None,
    *,
    resolve_module: Callable[[str], Any | None] | None = None,
    **runtime_options: Any,
) -> tuple[threading.Event, threading.Thread, list[int]]:
    if resolve_module is None:
        resolve_module = lambda type_id: SimpleNamespace(run=run_module) if run_module else None
    runtime = WorkerRuntime(
        server.url,
        "token",
        "w",
        "W",
        (),
        resolve_module=resolve_module,
        request_timeout_s=0.2,
        retry_delays_s=(0.05,),
        result_retry_s=0.05,
        result_deadline_s=0.6,
        shutdown_timeout_s=0.3,
        **runtime_options,
    )
    stop = threading.Event()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(runtime.run(stop)), daemon=True)
    thread.start()
    return stop, thread, result


def stop_runtime(stop: threading.Event, thread: threading.Thread, timeout: float = 2.0) -> None:
    stop.set()
    thread.join(timeout)
    assert not thread.is_alive(), "WorkerRuntime.run() blieb nach Stopp hängen"


def job(job_id: str = "j1", type_id: str = "x", path: str = "/x") -> dict[str, Any]:
    return {
        "job_id": job_id,
        "type_id": type_id,
        "settings": {},
        "assets": [{"id": "a1", "name": "asset", "path": path}],
    }
