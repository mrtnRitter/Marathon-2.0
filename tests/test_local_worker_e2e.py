"""HTTP integration test for local-worker discovery and filesystem requests."""

import json
import socket
from threading import Event, Thread
from time import sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn
from sqlalchemy import text

from auth_helpers import sign_in
from api_worker_helpers import _worker
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.api import local_fs
from marathon.worker import fs_listing
from marathon.worker.runtime import WorkerRuntime


def _get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 15) -> tuple[int, dict]:
    request = Request(url, headers=headers or {}, method="GET")
    try:
        response = urlopen(request, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.loads(response.read())


def test_local_worker_discovery_and_listing_over_http(db_engine, tmp_path, monkeypatch):
    worker_id = "local-worker-e2e"
    worker_token = f"worker-token-{worker_id}"
    _worker(db_engine, worker_id, name="Testrechner")
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=static_dir, engine=db_engine, worker_token="server-test-token")
    sign_in(app, AuthUser("e2e-user", "e2e@test.local", "E2E", "user", "e2e-session"))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical"))
    server_thread = Thread(target=server.run, name="local-worker-e2e-server", daemon=True)
    server_thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            if not server_thread.is_alive():
                raise AssertionError("Testserver konnte nicht gestartet werden")
            sleep(0.025)
        assert server.started, "Testserver wurde nicht bereit"
        base_url = f"http://127.0.0.1:{port}/api/v1"

        runtime = WorkerRuntime(base_url.removesuffix("/api/v1"), worker_token, worker_id, "Testrechner", [])
        status, token_result = runtime._post("/worker/presence-token", {}, 5)
        assert status == 200
        presence_token = token_result["presence_token"]
        presence_headers = {"X-Marathon-Worker-Presence": presence_token}
        status, worker_result = _get_json(f"{base_url}/local-worker", presence_headers)
        assert status == 200
        assert worker_result["worker_id"] == worker_id
        assert worker_result["worker_name"] == "Testrechner"

        mapped_dir = tmp_path / "mapped-drive"
        mapped_dir.mkdir()
        (mapped_dir / "clip.mov").write_bytes(b"clip")
        (mapped_dir / "stills").mkdir()
        native_path = fs_listing._native_path
        monkeypatch.setattr(
            fs_listing, "_native_path",
            lambda path: str(mapped_dir) if path == r"C:\Ingest" else native_path(path),
        )
        listing_result: list[tuple[int, dict]] = []
        listing_errors: list[BaseException] = []

        def request_listing() -> None:
            try:
                listing_result.append(_get_json(
                    f"{base_url}/local-worker/entries?worker_id={worker_id}&path=C%3A%5CIngest&include_files=true",
                    presence_headers,
                ))
            except BaseException as error:
                listing_errors.append(error)

        listing_thread = Thread(target=request_listing, name="local-worker-e2e-listing", daemon=True)
        listing_thread.start()
        request_id = None
        for _ in range(200):
            with db_engine.connect() as connection:
                request_id = connection.execute(
                    text("SELECT id FROM worker_fs_requests WHERE worker_id = :worker_id"),
                    {"worker_id": worker_id},
                ).scalar_one_or_none()
            if request_id is not None:
                break
            sleep(0.01)
        assert request_id is not None, "Server hat keine Ordner-Anfrage angelegt"

        poll_status, poll_result = runtime._post("/worker/poll", {
            "worker_id": worker_id, "running": [], "available": True,
            "availability_reason": "", "availability_revision": 0,
        }, 5)
        assert poll_status == 200
        assert poll_result["fs"] == [{"id": request_id, "path": r"C:\Ingest", "include_files": True, "purpose": "listing"}]
        handled, _ = runtime._handle_poll(poll_result, Event())
        assert handled is None
        listing_thread.join(timeout=10)
        assert not listing_thread.is_alive(), "Ordner-Anfrage wurde nicht abgeschlossen"
        assert not listing_errors
        assert listing_result and listing_result[0][0] == 200
        listing = listing_result[0][1]
        assert listing["worker_id"] == worker_id
        assert listing["path"] == r"C:\Ingest"
        assert listing["parent"] == "C:\\"
        assert [entry["name"] for entry in listing["entries"]] == ["stills", "clip.mov"]
        assert {entry["path"] for entry in listing["entries"]} == {
            r"C:\Ingest\stills", r"C:\Ingest\clip.mov",
        }

        deletion_finished = Event()
        delete_request = local_fs._delete_request

        def delete_and_signal(engine, request_id):
            delete_request(engine, request_id)
            deletion_finished.set()

        monkeypatch.setattr(local_fs, "_delete_request", delete_and_signal)
        monkeypatch.setattr(local_fs, "fs_request_timeout_s", 0.15)
        timeout_status, timeout_result = _get_json(
            f"{base_url}/local-worker/entries?worker_id={worker_id}&path=&include_files=true",
            presence_headers,
            timeout=5,
        )
        assert timeout_status == 504
        assert timeout_result == {"detail": "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"}
        assert deletion_finished.wait(5), "Hintergrundlöschung wurde nicht abgeschlossen"
        with db_engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM worker_fs_requests")).scalar_one() == 0
    finally:
        server.should_exit = True
        server_thread.join(timeout=10)
        if server_thread.is_alive():
            server.force_exit = True
            server_thread.join(timeout=5)
