from __future__ import annotations

import queue
import threading
import time
from typing import Any

import pytest

import marathon.worker.runtime as worker_runtime
from marathon.common.folder_scan import FileStat, FolderUnavailable, ScanStopped
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
from marathon.worker.runtime import WorkerRuntime
from worker_runtime_helpers import WorkerTestServer, start_runtime, stop_runtime, wait_until


def make_runtime() -> WorkerRuntime:
    return WorkerRuntime("http://127.0.0.1:1", "token", "w", "W", (), request_timeout_s=0.2)


def scan_request(request_id: str = "scan-1", path: str = "/watch", **values: Any) -> dict[str, Any]:
    return {
        "id": request_id, "path": path, "recursive": True, "include": [".mxf"], "exclude": [".tmp"],
        "page_files": 5000, "heartbeat_s": 20, **values,
    }


def configure_fast_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_runtime, "scan_page_timeout_s", 0.2)
    monkeypatch.setattr(worker_runtime, "scan_retry_delays_s", (0.01, 0.02))


def install_posts(runtime: WorkerRuntime, monkeypatch: pytest.MonkeyPatch, handler: Any = None):
    posts: list[tuple[str, dict[str, Any], float]] = []
    lock = threading.Lock()

    def post(path: str, payload: dict[str, Any], timeout_s: float) -> tuple[int | None, dict[str, Any]]:
        with lock:
            posts.append((path, dict(payload), timeout_s))
            index = len(posts)
        return handler(path, payload, timeout_s, index) if handler else (200, {})

    monkeypatch.setattr(runtime, "_post", post)
    return posts


def wait_finished(runtime: WorkerRuntime, request_id: str) -> None:
    assert wait_until(lambda: request_id not in runtime._scan_request_ids, timeout=2)


def scan_posts(posts: list[tuple[str, dict[str, Any], float]], request_id: str, suffix: str = "/pages"):
    return [post for post in posts if post[0].endswith(f"/scan-requests/{request_id}{suffix}")]


def test_scan_request_sends_sequential_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    monkeypatch.setattr(worker_runtime, "scan_default_heartbeat_s", 60)
    entries = [(f"/watch/{index}.mxf", FileStat(index, index + 100)) for index in range(12)]
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter(entries))

    runtime._handle_poll({"scan": [scan_request(page_files=5)]}, threading.Event())
    wait_finished(runtime, "scan-1")

    pages = scan_posts(posts, "scan-1")
    assert [payload["seq"] for _, payload, _ in pages] == [0, 1, 2]
    assert [len(payload["files"]) for _, payload, _ in pages] == [5, 5, 2]
    assert [payload["done"] for _, payload, _ in pages] == [False, False, True]
    assert [payload["files"][0]["path"] for _, payload, _ in pages] == [
        "/watch/0.mxf", "/watch/5.mxf", "/watch/10.mxf",
    ]
    assert all(path.endswith("/pages") and timeout == worker_runtime.scan_page_timeout_s for path, _, timeout in pages)


def test_terminal_page_is_sent_when_listing_finishes_during_queue_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    queued = threading.Event()
    original_queue = queue.Queue

    class RacingQueue(original_queue):
        def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
            super().put(item, block, timeout)
            queued.set()

        def get(self, block: bool = True, timeout: float | None = None) -> Any:
            if block and timeout is not None:
                if not queued.wait(1):
                    raise queue.Empty
                raise queue.Empty
            return super().get(block, timeout)

    monkeypatch.setattr(worker_runtime.queue, "Queue", RacingQueue)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter(()))

    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())
    wait_finished(runtime, "scan-1")

    assert scan_posts(posts, "scan-1")[0][1] == {"seq": 0, "files": [], "done": True}


def test_empty_folder_sends_one_terminal_page(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter(()))

    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())
    wait_finished(runtime, "scan-1")

    assert scan_posts(posts, "scan-1")[0][1] == {"seq": 0, "files": [], "done": True}


def test_missing_folder_sends_page_error(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)

    def missing(settings: Any, stop: threading.Event):
        raise FolderUnavailable("Ordner nicht gefunden: /watch")
        yield

    monkeypatch.setattr(worker_runtime, "iter_folder", missing)
    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())
    wait_finished(runtime, "scan-1")

    assert scan_posts(posts, "scan-1")[0][1] == {"error": "Ordner nicht gefunden: /watch"}


@pytest.mark.parametrize("first_status", [None, 503])
def test_page_retries_same_sequence_until_accepted(monkeypatch: pytest.MonkeyPatch, first_status: int | None) -> None:
    configure_fast_scan(monkeypatch)
    runtime = make_runtime()
    monkeypatch.setattr(worker_runtime, "scan_default_heartbeat_s", 60)
    calls: list[tuple[str, dict[str, Any]]] = []

    def post(path: str, payload: dict[str, Any], timeout_s: float) -> tuple[int | None, dict[str, Any]]:
        calls.append((path, dict(payload)))
        return (first_status if len(calls) == 1 else 200), {}

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter([("/watch/a.mxf", FileStat(1, 2))]))
    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())
    wait_finished(runtime, "scan-1")

    pages = [(path, payload) for path, payload in calls if path.endswith("/pages")]
    assert len(pages) == 2
    assert pages[0] == pages[1]
    assert pages[0][1]["seq"] == 0


def test_conflict_stops_without_sending_remaining_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    calls: list[tuple[str, dict[str, Any]]] = []

    def post(path: str, payload: dict[str, Any], timeout_s: float) -> tuple[int, dict[str, Any]]:
        calls.append((path, dict(payload)))
        return 409, {}

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter(
        (f"/watch/{i}.mxf", FileStat(i, i)) for i in range(10)
    ))
    runtime._handle_poll({"scan": [scan_request(page_files=2)]}, threading.Event())
    wait_finished(runtime, "scan-1")

    assert len([call for call in calls if call[0].endswith("/pages")]) == 1


def test_heartbeat_is_sent_while_page_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_fast_scan(monkeypatch)
    runtime = make_runtime()
    page_entered = threading.Event()
    release_page = threading.Event()
    posts: list[tuple[str, dict[str, Any], float]] = []
    lock = threading.Lock()

    def post(path: str, payload: dict[str, Any], timeout_s: float):
        with lock:
            posts.append((path, dict(payload), timeout_s))
        if path.endswith("/pages"):
            page_entered.set()
            release_page.wait(2)
        return 200, {}

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter([("/watch/a.mxf", FileStat(1, 2))]))
    runtime._handle_poll({"scan": [scan_request(heartbeat_s=1)]}, threading.Event())
    try:
        assert page_entered.wait(1)
        assert wait_until(lambda: any(path.endswith("/heartbeat") for path, _, _ in posts), timeout=1.5)
        assert next(payload for path, payload, _ in posts if path.endswith("/heartbeat")) == {}
    finally:
        release_page.set()
    wait_finished(runtime, "scan-1")


def test_listing_never_gets_ahead_of_unconfirmed_page(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    page_entered = threading.Event()
    release_page = threading.Event()
    pulled: list[int] = []

    def listing(settings: Any, stop: threading.Event):
        for index in range(20):
            pulled.append(index)
            yield f"/watch/{index}.mxf", FileStat(index, index)

    def post(path: str, payload: dict[str, Any], timeout_s: float):
        if path.endswith("/pages"):
            page_entered.set()
            release_page.wait(2)
        return 200, {}

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", listing)
    monkeypatch.setattr(worker_runtime, "scan_default_heartbeat_s", 60)
    runtime._handle_poll({"scan": [scan_request(page_files=4)]}, threading.Event())
    try:
        assert page_entered.wait(1)
        assert len(pulled) == 4
    finally:
        release_page.set()
    wait_finished(runtime, "scan-1")


def test_unresponsive_scan_does_not_block_next_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    server = WorkerTestServer()
    scan_started = threading.Event()
    poll_count = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal poll_count
        poll_count += 1
        if poll_count == 1:
            return 200, {"jobs": [], "cancel": [], "scan": [scan_request()]}
        return 200, {"jobs": [], "cancel": []}

    def listing(settings: Any, stop: threading.Event):
        scan_started.set()
        stop.wait(3)
        raise ScanStopped()
        yield

    server.routes["poll"] = poll
    monkeypatch.setattr(worker_runtime, "iter_folder", listing)
    stop, thread, _ = start_runtime(server)
    try:
        assert scan_started.wait(1)
        assert wait_until(lambda: len(server.matching("/poll")) >= 2, timeout=1.5)
    finally:
        stop_runtime(stop, thread)
        server.close()


def test_stop_during_hanging_page_finishes_without_later_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    stop = threading.Event()
    page_entered = threading.Event()
    calls: list[str] = []

    def post(path: str, payload: dict[str, Any], timeout_s: float):
        calls.append(path)
        if path.endswith("/pages"):
            page_entered.set()
            stop.wait(3)
        return 200, {}

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, scan_stop: iter(
        [("/watch/a.mxf", FileStat(1, 2))]
    ))
    runtime._handle_poll({"scan": [scan_request()]}, stop)
    assert page_entered.wait(1)
    started = time.monotonic()
    stop.set()
    wait_finished(runtime, "scan-1")
    assert time.monotonic() - started <= 1
    sent = list(calls)
    time.sleep(0.05)
    assert calls == sent


def test_stop_during_page_retry_releases_scan_and_sends_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    stop = threading.Event()
    first_page_attempt = threading.Event()
    calls: list[str] = []
    monkeypatch.setattr(worker_runtime, "scan_retry_delays_s", (10,))
    monkeypatch.setattr(worker_runtime, "scan_default_heartbeat_s", 60)

    def post(path: str, payload: dict[str, Any], timeout_s: float):
        calls.append(path)
        first_page_attempt.set()
        return 503, {}

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, scan_stop: iter(
        [("/watch/a.mxf", FileStat(1, 2))]
    ))
    runtime._handle_poll({"scan": [scan_request(page_files=1)]}, stop)
    assert first_page_attempt.wait(1)
    stop.set()
    wait_finished(runtime, "scan-1")
    assert calls == ["/worker/scan-requests/scan-1/pages"]
    assert runtime._scan_semaphore.acquire(blocking=False)
    runtime._scan_semaphore.release()


def test_stop_during_hanging_heartbeat_ends_heartbeat_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    stop = threading.Event()
    heartbeat_entered = threading.Event()
    release_request = threading.Event()
    calls: list[str] = []

    def post(path: str, payload: dict[str, Any], timeout_s: float):
        calls.append(path)
        if path.endswith("/heartbeat"):
            heartbeat_entered.set()
            release_request.wait(3)
        return 200, {}

    def listing(settings: Any, scan_stop: threading.Event):
        scan_stop.wait(3)
        raise ScanStopped()
        yield

    monkeypatch.setattr(runtime, "_post", post)
    monkeypatch.setattr(worker_runtime, "iter_folder", listing)
    runtime._handle_poll({"scan": [scan_request(heartbeat_s=1)]}, stop)
    try:
        assert heartbeat_entered.wait(1.5)
        stop.set()
        wait_finished(runtime, "scan-1")
        heartbeat_name = "marathon-worker-scan-heartbeat-scan-1"
        assert wait_until(lambda: not any(
            thread.name == heartbeat_name and thread.is_alive() for thread in threading.enumerate()
        ), timeout=1)
        calls_after_stop = list(calls)
        release_request.set()
        time.sleep(0.05)
        assert calls == calls_after_stop
        assert runtime._scan_semaphore.acquire(blocking=False)
        runtime._scan_semaphore.release()
    finally:
        release_request.set()


def test_unexpected_listing_error_has_no_traceback_and_releases_request(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)

    def broken_listing(settings: Any, stop: threading.Event):
        raise RuntimeError("scan failed")
        yield

    monkeypatch.setattr(worker_runtime, "iter_folder", broken_listing)
    runtime._handle_poll({"scan": [scan_request()]}, threading.Event())
    wait_finished(runtime, "scan-1")

    payload = scan_posts(posts, "scan-1")[0][1]
    assert payload == {"error": "scan failed"}
    assert "Traceback" not in payload["error"]
    assert runtime._scan_semaphore.acquire(blocking=False)
    runtime._scan_semaphore.release()


def test_third_concurrent_scan_reports_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    stop = threading.Event()
    entered = threading.Event()

    def listing(settings: Any, scan_stop: threading.Event):
        entered.set()
        scan_stop.wait(3)
        raise ScanStopped()
        yield

    monkeypatch.setattr(worker_runtime, "iter_folder", listing)
    runtime._handle_poll({"scan": [scan_request("one"), scan_request("two"), scan_request("three", "/other")]}, stop)
    try:
        assert entered.wait(1)
        assert wait_until(lambda: bool(scan_posts(posts, "three")))
        assert scan_posts(posts, "three")[0][1] == {
            "error": "Ordner antwortet nicht: /other (vorherige Prüfung läuft noch)"
        }
    finally:
        stop.set()
        assert wait_until(lambda: not ({"one", "two", "three"} & runtime._scan_request_ids), timeout=2)


def test_invalid_page_and_heartbeat_settings_use_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    monkeypatch.setattr(worker_runtime, "scan_default_page_files", 2)
    monkeypatch.setattr(worker_runtime, "scan_default_heartbeat_s", 60)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, stop: iter(
        (f"/watch/{index}.mxf", FileStat(index, index)) for index in range(3)
    ))

    runtime._handle_poll({"scan": [scan_request(page_files=True, heartbeat_s=0)]}, threading.Event())
    wait_finished(runtime, "scan-1")

    pages = scan_posts(posts, "scan-1")
    assert [len(payload["files"]) for _, payload, _ in pages] == [2, 1]
    assert [payload["done"] for _, payload, _ in pages] == [False, True]


def test_duplicate_id_and_malformed_entries_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    calls: list[int] = []
    stop = threading.Event()

    def listing(settings: Any, stop: threading.Event):
        calls.append(1)
        stop.wait(2)
        raise ScanStopped()
        yield

    monkeypatch.setattr(worker_runtime, "iter_folder", listing)
    malformed = [
        {"id": "missing-path", "recursive": False, "include": [], "exclude": []},
        {**scan_request("bad-recursive"), "recursive": 1},
        {**scan_request("bad-include"), "include": ".mxf"},
        {**scan_request("bad-exclude"), "exclude": [".tmp", 1]},
    ]
    runtime._handle_poll({"scan": malformed + [scan_request(), scan_request(path="/different") ]}, stop)
    try:
        assert wait_until(lambda: len(calls) == 1)
        assert len(calls) == 1
        assert not posts
    finally:
        stop.set()
        wait_finished(runtime, "scan-1")



@pytest.mark.parametrize(
    "login_error",
    [ShareLoginDenied("srv"), ShareLoginFailed("srv", 1460)],
)
def test_share_login_error_prevents_watchfolder_scan(
    monkeypatch: pytest.MonkeyPatch,
    login_error: Exception,
) -> None:
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    login_calls: list[tuple[str, str, str]] = []

    def ensure_login(server: str, username: str, password: str, **_kwargs: Any) -> None:
        login_calls.append((server, username, password))
        raise login_error

    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: False)
    monkeypatch.setattr(worker_runtime, "ensure_login", ensure_login)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda *_: pytest.fail("scan started before login"))
    runtime._handle_poll({"scan": [scan_request(credentials=[{
        "server": "srv", "username": "alice", "password": "scan-secret",
    }])]}, threading.Event())
    wait_finished(runtime, "scan-1")

    assert login_calls == [("srv", "alice", "scan-secret")]
    assert scan_posts(posts, "scan-1")[0][1] == {"error": str(login_error)}


def test_stop_during_share_login_suppresses_watchfolder_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    entered = threading.Event()
    release = threading.Event()
    runtime = make_runtime()
    posts = install_posts(runtime, monkeypatch)
    stop = threading.Event()
    listing_calls: list[str] = []

    def ensure_login(*_args: Any, **_kwargs: Any) -> None:
        entered.set()
        assert release.wait(3), "Test hat die Anmeldung nicht freigegeben"

    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: False)
    monkeypatch.setattr(worker_runtime, "ensure_login", ensure_login)
    monkeypatch.setattr(worker_runtime, "iter_folder", lambda settings, _stop: listing_calls.append(settings.path) or iter(()))
    try:
        runtime._handle_poll({"scan": [scan_request(credentials=[{
            "server": "srv", "username": "alice", "password": "scan-secret",
        }])]}, stop)
        assert entered.wait(1)
        stop.set()
    finally:
        release.set()
    wait_finished(runtime, "scan-1")
    assert listing_calls == []
    assert posts == []
