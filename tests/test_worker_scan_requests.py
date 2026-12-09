from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest

import marathon.worker.runtime as worker_runtime
from marathon.modules.watchfolder.scan import FileStat, FolderUnavailable, ScanStopped
from marathon.worker.runtime import WorkerRuntime
from worker_runtime_helpers import WorkerTestServer, start_runtime, stop_runtime, wait_until


def make_runtime() -> WorkerRuntime:
    return WorkerRuntime("http://127.0.0.1:1", "token", "w", "W", (), request_timeout_s=0.2)


def scan_request(request_id: str = "scan-1", path: str = "/watch") -> dict[str, Any]:
    return {"id": request_id, "path": path, "recursive": True, "include": [".mxf"], "exclude": [".tmp"]}


def record_posts(runtime: WorkerRuntime, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any], float]]:
    posts: list[tuple[str, dict[str, Any], float]] = []
    lock = threading.Lock()

    def post(path: str, payload: dict[str, Any], timeout_s: float) -> tuple[int, dict[str, Any]]:
        with lock:
            posts.append((path, dict(payload), timeout_s))
        return 200, {}

    monkeypatch.setattr(runtime, "_post", post)
    return posts


def wait_for_post(posts: list[tuple[str, dict[str, Any], float]], request_id: str) -> tuple[str, dict[str, Any], float]:
    assert wait_until(lambda: any(path.endswith(f"/scan-requests/{request_id}/result") for path, _, _ in posts))
    return next(item for item in posts if item[0].endswith(f"/scan-requests/{request_id}/result"))


def test_scan_request_sends_file_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = record_posts(runtime, monkeypatch)
    observed: list[tuple[Any, float, threading.Event | None]] = []

    def list_folder(settings: Any, timeout_s: float, stop: threading.Event | None) -> dict[str, FileStat]:
        observed.append((settings, timeout_s, stop))
        return {
            "/watch/one.mxf": FileStat(17, 1234),
            "/watch/two.mxf": FileStat(29, 5678),
        }

    monkeypatch.setattr(worker_runtime, "list_folder", list_folder)
    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())

    path, payload, timeout_s = wait_for_post(posts, "scan-1")
    assert path == "/worker/scan-requests/scan-1/result"
    settings, listing_timeout_s, scan_stop = observed[0]
    assert (settings.path, settings.include, settings.exclude, settings.wait_s, settings.recursive) == (
        "/watch", (".mxf",), (".tmp",), 0, True
    )
    assert listing_timeout_s == worker_runtime.scan_listing_timeout_s
    assert scan_stop is not None
    assert payload == {"files": [
        {"path": "/watch/one.mxf", "size": 17, "mtime_ns": 1234},
        {"path": "/watch/two.mxf", "size": 29, "mtime_ns": 5678},
    ]}
    assert timeout_s == worker_runtime.scan_result_timeout_s


def test_scan_request_reports_folder_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = record_posts(runtime, monkeypatch)
    monkeypatch.setattr(
        worker_runtime,
        "list_folder",
        lambda settings, timeout_s, stop: (_ for _ in ()).throw(FolderUnavailable("unreadable")),
    )

    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())

    assert wait_for_post(posts, "scan-1")[1] == {"error": "unreadable"}


def test_third_concurrent_scan_reports_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = record_posts(runtime, monkeypatch)
    stop = threading.Event()
    entered = 0
    entered_lock = threading.Lock()

    def list_folder(settings: Any, timeout_s: float, scan_stop: threading.Event) -> dict[str, FileStat]:
        nonlocal entered
        with entered_lock:
            entered += 1
        scan_stop.wait(2)
        raise ScanStopped()

    monkeypatch.setattr(worker_runtime, "list_folder", list_folder)
    try:
        runtime._handle_poll({"scan": [scan_request("one"), scan_request("two"), scan_request("three", "/other")]}, stop)
        assert wait_until(lambda: entered == 2)
        _, payload, timeout_s = wait_for_post(posts, "three")
        assert payload == {"error": "Ordner antwortet nicht: /other (vorherige Prüfung läuft noch)"}
        assert timeout_s == worker_runtime.scan_result_timeout_s
    finally:
        stop.set()


def test_scan_request_rejects_more_than_file_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = record_posts(runtime, monkeypatch)
    monkeypatch.setattr(worker_runtime, "scan_max_files", 2)
    monkeypatch.setattr(
        worker_runtime,
        "list_folder",
        lambda settings, timeout_s, stop: {str(index): FileStat(index, index) for index in range(3)},
    )

    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())

    assert wait_for_post(posts, "scan-1")[1] == {
        "error": "Ordner enthält mehr als 100.000 Dateien: /watch"
    }


def test_duplicate_scan_id_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = record_posts(runtime, monkeypatch)
    stop = threading.Event()
    calls = 0

    def list_folder(settings: Any, timeout_s: float, scan_stop: threading.Event) -> dict[str, FileStat]:
        nonlocal calls
        calls += 1
        scan_stop.wait(2)
        raise ScanStopped()

    monkeypatch.setattr(worker_runtime, "list_folder", list_folder)
    try:
        runtime._handle_poll({"scan": [scan_request()]}, stop)
        assert wait_until(lambda: calls == 1)
        runtime._handle_poll({"scan": [scan_request(path="/different")]}, stop)
        assert calls == 1
        assert not posts
    finally:
        stop.set()


def test_unresponsive_scan_does_not_block_next_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    server = WorkerTestServer()
    scan_sent = threading.Event()
    poll_count = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal poll_count
        poll_count += 1
        if poll_count == 1:
            return 200, {"jobs": [], "cancel": [], "scan": [scan_request()]}
        return 200, {"jobs": [], "cancel": []}

    def list_folder(settings: Any, timeout_s: float, stop: threading.Event) -> dict[str, FileStat]:
        scan_sent.set()
        stop.wait(3)
        raise ScanStopped()

    server.routes["poll"] = poll
    monkeypatch.setattr(worker_runtime, "list_folder", list_folder)
    stop, thread, _ = start_runtime(server)
    try:
        assert scan_sent.wait(1)
        assert wait_until(lambda: len(server.matching("/poll")) >= 2, timeout=1.5)
    finally:
        stop_runtime(stop, thread)
        server.close()


def test_stop_ends_hanging_scan_without_sending_result(monkeypatch: pytest.MonkeyPatch) -> None:
    server = WorkerTestServer()
    list_started = threading.Event()

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        return 200, {"jobs": [], "cancel": [], "scan": [scan_request()]}

    def list_folder(settings: Any, timeout_s: float, stop: threading.Event) -> dict[str, FileStat]:
        list_started.set()
        stop.wait(5)
        raise ScanStopped()

    server.routes["poll"] = poll
    monkeypatch.setattr(worker_runtime, "list_folder", list_folder)
    stop, thread, _ = start_runtime(server)
    try:
        assert list_started.wait(1)
        stop_runtime(stop, thread)
        assert wait_until(
            lambda: not any(t.name == "marathon-worker-scan" for t in threading.enumerate()), timeout=1
        )
        with server.lock:
            assert not any("/scan-requests/" in request["path"] for request in server.requests)
    finally:
        if thread.is_alive():
            stop_runtime(stop, thread)
        server.close()


def test_incomplete_or_mistyped_scan_requests_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = record_posts(runtime, monkeypatch)
    calls = []
    monkeypatch.setattr(worker_runtime, "list_folder", lambda *args: calls.append(args) or {})
    malformed = [
        {"id": "missing-path", "recursive": False, "include": [], "exclude": []},
        {**scan_request("bad-recursive"), "recursive": 1},
        {**scan_request("bad-include"), "include": ".mxf"},
        {**scan_request("bad-exclude"), "exclude": [".tmp", 1]},
    ]

    runtime._handle_poll({"scan": malformed}, threading.Event())

    assert not calls
    assert not posts



def test_worker_capabilities_appends_watchfolder_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        calls.append((command, kwargs))
        return SimpleNamespace(stdout='{"version":"test","capabilities":["worker","watchfolder"]}')

    monkeypatch.setattr(worker_runtime.subprocess, "run", run)

    assert worker_runtime.worker_capabilities(lambda: ["python", "-m", "marathon.worker.module_host"]) == [
        "worker", "watchfolder",
    ]
    assert calls[0][0] == ["python", "-m", "marathon.worker.module_host", "--catalog"]
    assert calls[0][1]["timeout"] == worker_runtime.catalog_timeout_s
