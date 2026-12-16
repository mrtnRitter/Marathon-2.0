from __future__ import annotations

from datetime import datetime
from pathlib import Path
import threading
import time
from typing import Any

import pytest

from marathon.worker import fs_listing
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
import marathon.worker.runtime as worker_runtime
from marathon.worker.runtime import WorkerRuntime


def test_list_local_returns_sorted_entry_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "zeta").mkdir()
    (tmp_path / "Alpha").mkdir()
    file_path = tmp_path / "Photo.JPG"
    file_path.write_bytes(b"abc")
    monkeypatch.setattr(fs_listing, "_native_path", lambda _: str(tmp_path))

    result = fs_listing.list_local("C:/Base/", True)

    assert result["path"] == "C:\\Base"
    assert result["parent"] == "C:\\"
    assert [entry["name"] for entry in result["entries"]] == ["Alpha", "zeta", "Photo.JPG"]
    assert result["entries"][0]["path"] == "C:\\Base\\Alpha"
    assert result["entries"][0]["is_dir"] is True
    assert result["entries"][0]["size"] is None
    file_entry = result["entries"][-1]
    assert file_entry["path"] == "C:\\Base\\Photo.JPG"
    assert file_entry["is_dir"] is False
    assert file_entry["size"] == 3
    assert file_entry["ext"] == ".jpg"
    assert datetime.strptime(file_entry["modified_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert result["total_count"] == 3
    assert result["truncated"] is False


def test_list_local_can_exclude_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "folder").mkdir()
    (tmp_path / "file.txt").write_text("x")
    monkeypatch.setattr(fs_listing, "_native_path", lambda _: str(tmp_path))

    result = fs_listing.list_local("C:\\", False)

    assert [entry["name"] for entry in result["entries"]] == ["folder"]
    assert result["total_count"] == 1


def test_list_local_caps_entries_but_counts_every_readable_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "Folder").mkdir()
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.txt").write_text("b")
    monkeypatch.setattr(fs_listing, "_native_path", lambda _: str(tmp_path))
    monkeypatch.setattr(fs_listing, "max_entries", 2)

    result = fs_listing.list_local("C:\\", True)

    assert [entry["name"] for entry in result["entries"]] == ["Folder", "a.txt"]
    assert result["total_count"] == 3
    assert result["truncated"] is True


def test_list_local_lists_drives_without_stat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fs_listing, "_list_drives", lambda: ["D:\\", "C:\\"])

    result = fs_listing.list_local("", True)

    assert result == {
        "path": "",
        "parent": None,
        "entries": [
            {"name": "C:", "path": "C:\\", "is_dir": True, "size": None, "modified_at": None, "ext": ""},
            {"name": "D:", "path": "D:\\", "is_dir": True, "size": None, "modified_at": None, "ext": ""},
        ],
        "total_count": 2,
        "truncated": False,
    }


@pytest.mark.parametrize(
    ("path", "parent"),
    [("C:\\", ""), ("C:\\A", "C:\\")],
)
def test_list_local_parent_paths(
    path: str, parent: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path if path.endswith("\\") else tmp_path / "A"
    target.mkdir(exist_ok=True)
    monkeypatch.setattr(fs_listing, "_native_path", lambda _: str(target))

    assert fs_listing.list_local(path, False)["parent"] == parent


def test_check_folder_accepts_readable_absolute_directory(tmp_path: Path) -> None:
    path = str(tmp_path)
    assert path.startswith("/")

    assert fs_listing.check_folder(path) is None


def test_check_folder_missing_path_maps_to_not_found(tmp_path: Path) -> None:
    error: BaseException | None = None
    try:
        fs_listing.check_folder(str(tmp_path / "missing"))
    except OSError as caught:
        error = caught

    assert error is not None
    assert fs_listing.error_kind(error) == "not_found"


def test_check_folder_relative_path_maps_to_not_found() -> None:
    error: BaseException | None = None
    try:
        fs_listing.check_folder("relative/share")
    except OSError as caught:
        error = caught

    assert error is not None
    assert fs_listing.error_kind(error) == "not_found"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (FileNotFoundError("missing"), "not_found"),
        (NotADirectoryError("not a directory"), "not_found"),
        (PermissionError("denied"), "no_access"),
        (OSError("unreadable"), "unreadable"),
        (ValueError("invalid path"), "unreadable"),
    ],
)
def test_error_kind(error: BaseException, expected: str) -> None:
    assert fs_listing.error_kind(error) == expected


@pytest.mark.parametrize("path", ["C:\\..\\secret", "/", "\\\\server\\share", "C:"])
def test_list_local_rejects_invalid_windows_paths(path: str) -> None:
    with pytest.raises(ValueError):
        fs_listing.list_local(path, True)


def _runtime() -> WorkerRuntime:
    return WorkerRuntime("https://localhost", "token", "w", "W", ())


def _wait(event: threading.Event) -> None:
    assert event.wait(1), "Worker-FS-Anfrage wurde nicht abgeschlossen"


def test_handle_poll_sends_listing_result_in_fs_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    finished = threading.Event()
    posts: list[tuple[str, dict[str, Any], float, str]] = []

    def list_local(path: str, include_files: bool) -> dict[str, Any]:
        return {"path": path, "include_files": include_files}

    runtime = _runtime()
    monkeypatch.setattr(fs_listing, "list_local", list_local)
    runtime._post = lambda path, payload, timeout: (
        posts.append((path, dict(payload), timeout, threading.current_thread().name)) or finished.set() or (200, {})
    )

    runtime._handle_poll({"fs": [{"id": "req-1", "path": "C:\\Data", "include_files": False}]}, threading.Event())

    _wait(finished)
    assert posts == [(
        "/worker/fs-requests/req-1/result",
        {"result": {"path": "C:\\Data", "include_files": False}},
        10,
        "marathon-worker-fs",
    )]


def test_handle_poll_sends_share_check_result_without_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    finished = threading.Event()
    checked_paths: list[str] = []
    listing_calls: list[str] = []
    posts: list[tuple[str, dict[str, Any], float, str]] = []
    runtime = _runtime()

    def check_folder(path: str) -> None:
        checked_paths.append(path)

    def list_local(path: str, _include_files: bool) -> dict[str, Any]:
        listing_calls.append(path)
        return {"path": path}

    monkeypatch.setattr(fs_listing, "check_folder", check_folder)
    monkeypatch.setattr(fs_listing, "list_local", list_local)
    runtime._post = lambda path, payload, timeout: (
        posts.append((path, dict(payload), timeout, threading.current_thread().name))
        or finished.set()
        or (200, {})
    )

    runtime._handle_poll(
        {"fs": [{"id": "share", "path": "/mnt/media", "include_files": False, "purpose": "share_check"}]},
        threading.Event(),
    )

    _wait(finished)
    assert checked_paths == ["/mnt/media"]
    assert listing_calls == []
    assert posts == [
        ("/worker/fs-requests/share/result", {"result": {"ok": True}}, 10, "marathon-worker-fs")
    ]


def test_handle_poll_does_not_wait_for_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    entered = threading.Event()
    release = threading.Event()
    runtime = _runtime()

    def list_local(_path: str, _include_files: bool) -> dict[str, Any]:
        entered.set()
        release.wait(2)
        return {}

    monkeypatch.setattr(fs_listing, "list_local", list_local)
    runtime._post = lambda *_: (200, {})
    started = time.monotonic()
    runtime._handle_poll({"fs": [{"id": "req", "path": "C:\\", "include_files": True}]}, threading.Event())
    elapsed = time.monotonic() - started

    try:
        _wait(entered)
        assert elapsed < 0.1
    finally:
        release.set()


def test_fifth_concurrent_listing_reports_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    entered = threading.Event()
    release = threading.Event()
    entered_count = 0
    lock = threading.Lock()
    busy_sent = threading.Event()
    posts: list[dict[str, Any]] = []
    runtime = _runtime()

    def list_local(_path: str, _include_files: bool) -> dict[str, Any]:
        nonlocal entered_count
        with lock:
            entered_count += 1
            if entered_count == 4:
                entered.set()
        release.wait(2)
        return {}

    def post(_path: str, payload: dict[str, Any], _timeout: float) -> tuple[int, dict[str, Any]]:
        posts.append(dict(payload))
        if payload == {"error": "busy"}:
            busy_sent.set()
        return 200, {}

    monkeypatch.setattr(fs_listing, "list_local", list_local)
    runtime._post = post
    requests = [{"id": str(index), "path": "C:\\", "include_files": True} for index in range(5)]
    runtime._handle_poll({"fs": requests}, threading.Event())

    try:
        _wait(entered)
        _wait(busy_sent)
        assert posts.count({"error": "busy"}) == 1
    finally:
        release.set()


def test_stop_before_listing_finishes_suppresses_post(monkeypatch: pytest.MonkeyPatch) -> None:
    entered = threading.Event()
    release = threading.Event()
    process_finished = threading.Event()
    posts: list[Any] = []
    runtime = _runtime()
    stop = threading.Event()

    def list_local(_path: str, _include_files: bool) -> dict[str, Any]:
        entered.set()
        assert release.wait(5), "Test hat die Auflistung nicht freigegeben"
        return {}

    def post(*args: Any) -> tuple[int, dict[str, Any]]:
        posts.append(args)
        return 200, {}

    process = runtime._process_fs_request

    def track_process(*args: Any) -> None:
        try:
            process(*args)
        finally:
            process_finished.set()

    monkeypatch.setattr(fs_listing, "list_local", list_local)
    monkeypatch.setattr(runtime, "_process_fs_request", track_process)
    runtime._post = post
    runtime._handle_poll({"fs": [{"id": "req", "path": "C:\\", "include_files": True}]}, stop)
    _wait(entered)
    stop.set()
    release.set()
    _wait(process_finished)
    assert posts == []


@pytest.mark.parametrize("response", [(404, {}), (None, {})])
def test_result_post_failures_are_discarded_without_exception(
    monkeypatch: pytest.MonkeyPatch, response: tuple[int | None, dict[str, Any]]
) -> None:
    finished = threading.Event()
    runtime = _runtime()
    monkeypatch.setattr(fs_listing, "list_local", lambda *_: {})

    def post(*_args: Any) -> tuple[int | None, dict[str, Any]]:
        finished.set()
        return response

    runtime._post = post
    runtime._handle_poll({"fs": [{"id": "req", "path": "C:\\", "include_files": True}]}, threading.Event())
    _wait(finished)


def test_result_post_exception_is_discarded(monkeypatch: pytest.MonkeyPatch) -> None:
    finished = threading.Event()
    runtime = _runtime()
    monkeypatch.setattr(fs_listing, "list_local", lambda *_: {})

    def post(*_args: Any) -> None:
        finished.set()
        raise OSError("network unavailable")

    runtime._post = post
    runtime._handle_poll({"fs": [{"id": "req", "path": "C:\\", "include_files": True}]}, threading.Event())
    _wait(finished)


class _ReleaseTrackingSemaphore:
    def __init__(self) -> None:
        self.semaphore = threading.BoundedSemaphore(4)
        self.release_count = 0
        self.released = threading.Event()
        self.lock = threading.Lock()

    def acquire(self, *, blocking: bool) -> bool:
        return self.semaphore.acquire(blocking=blocking)

    def release(self) -> None:
        with self.lock:
            self.release_count += 1
            self.released.set()
        self.semaphore.release()


def _wait_for_fs_listing_threads() -> None:
    deadline = time.monotonic() + 1
    while any(thread.name == "marathon-worker-fs-listing" for thread in threading.enumerate()):
        if time.monotonic() >= deadline:
            pytest.fail("Ordner-Thread wurde nicht beendet")
        time.sleep(0.005)


def test_listing_exception_releases_slot_once(monkeypatch: pytest.MonkeyPatch) -> None:
    posted = threading.Event()
    runtime = _runtime()
    slots = _ReleaseTrackingSemaphore()
    monkeypatch.setattr(runtime, "_fs_listing_semaphore", slots)

    def fail_listing(_path: str, _include_files: bool) -> dict[str, Any]:
        raise OSError("drive unavailable")

    posts: list[dict[str, Any]] = []

    def post(_path: str, payload: dict[str, Any], _timeout: float) -> tuple[int, dict[str, Any]]:
        posts.append(dict(payload))
        posted.set()
        return 200, {}

    monkeypatch.setattr(fs_listing, "list_local", fail_listing)
    runtime._post = post
    runtime._handle_poll({"fs": [{"id": "error", "path": "C:\\", "include_files": True}]}, threading.Event())

    _wait(posted)
    assert posts == [{"error": "unreadable"}]
    assert slots.release_count == 1


def test_thread_start_failure_releases_slot_once(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = _runtime()
    slots = _ReleaseTrackingSemaphore()
    monkeypatch.setattr(runtime, "_fs_listing_semaphore", slots)
    posts: list[Any] = []

    class FailedThread:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def start(self) -> None:
            raise RuntimeError("simulated thread start failure")

    monkeypatch.setattr(worker_runtime.threading, "Thread", FailedThread)
    runtime._post = lambda *args: posts.append(args) or (200, {})
    runtime._handle_poll({"fs": [{"id": "start-failure", "path": "C:\\", "include_files": True}]}, threading.Event())

    assert posts == []
    assert slots.release_count == 1
    assert slots.semaphore.acquire(blocking=False)
    slots.semaphore.release()


def test_busy_listing_without_slot_does_not_release(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = _runtime()
    slots = _ReleaseTrackingSemaphore()
    monkeypatch.setattr(runtime, "_fs_listing_semaphore", slots)
    posts: list[dict[str, Any]] = []
    runtime._post = lambda _path, payload, _timeout: posts.append(dict(payload)) or (200, {})

    runtime._process_fs_request("busy", "C:\\", True, threading.Event(), False)

    assert posts == [{"error": "busy"}]
    assert slots.release_count == 0
    available_slots = sum(slots.semaphore.acquire(blocking=False) for _ in range(4))
    assert available_slots == 4
    for _ in range(available_slots):
        slots.semaphore.release()


def test_timed_out_listing_releases_slot_and_discards_late_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_started = threading.Event()
    release_first = threading.Event()
    first_finished = threading.Event()
    second_sent = threading.Event()
    posts: list[tuple[str, dict[str, Any]]] = []
    calls = 0
    calls_lock = threading.Lock()
    runtime = _runtime()
    slots = _ReleaseTrackingSemaphore()
    monkeypatch.setattr(runtime, "_fs_listing_semaphore", slots)
    monkeypatch.setattr(worker_runtime, "fs_listing_slot_timeout_s", 0.05)

    def list_local(_path: str, _include_files: bool) -> dict[str, int]:
        nonlocal calls
        with calls_lock:
            calls += 1
            call_number = calls
        if call_number == 1:
            first_started.set()
            assert release_first.wait(5), "Test hat die erste Auflistung nicht freigegeben"
            first_finished.set()
        return {"call": call_number}

    def post(path: str, payload: dict[str, Any], _timeout: float) -> tuple[int, dict[str, Any]]:
        posts.append((path, dict(payload)))
        if path.endswith("req-2/result"):
            second_sent.set()
        return 200, {}

    monkeypatch.setattr(fs_listing, "list_local", list_local)
    runtime._post = post
    stop = threading.Event()

    try:
        runtime._handle_poll({"fs": [{"id": "req-1", "path": "C:\\", "include_files": True}]}, stop)
        _wait(first_started)
        _wait(slots.released)
        assert slots.release_count == 1
        assert posts == []

        runtime._handle_poll({"fs": [{"id": "req-2", "path": "C:\\", "include_files": True}]}, stop)
        _wait(second_sent)
        assert posts == [(
            "/worker/fs-requests/req-2/result", {"result": {"call": 2}}
        )]
        assert slots.release_count == 2
    finally:
        release_first.set()
        if first_started.is_set():
            _wait(first_finished)
            _wait_for_fs_listing_threads()

    assert posts == [(
        "/worker/fs-requests/req-2/result", {"result": {"call": 2}}
    )]
    assert slots.release_count == 2


def test_timed_out_share_check_releases_slot_and_discards_late_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_started = threading.Event()
    release_first = threading.Event()
    first_finished = threading.Event()
    second_sent = threading.Event()
    posts: list[tuple[str, dict[str, Any]]] = []
    calls = 0
    calls_lock = threading.Lock()
    runtime = _runtime()
    slots = _ReleaseTrackingSemaphore()
    monkeypatch.setattr(runtime, "_fs_listing_semaphore", slots)
    monkeypatch.setattr(worker_runtime, "fs_listing_slot_timeout_s", 0.05)

    def check_folder(_path: str) -> None:
        nonlocal calls
        with calls_lock:
            calls += 1
            call_number = calls
        if call_number == 1:
            first_started.set()
            assert release_first.wait(5), "Test hat die erste Prüfung nicht freigegeben"
            first_finished.set()

    def post(path: str, payload: dict[str, Any], _timeout: float) -> tuple[int, dict[str, Any]]:
        posts.append((path, dict(payload)))
        if path.endswith("req-2/result"):
            second_sent.set()
        return 200, {}

    monkeypatch.setattr(fs_listing, "check_folder", check_folder)
    runtime._post = post
    stop = threading.Event()
    first = {"id": "req-1", "path": "/mnt/media", "include_files": False, "purpose": "share_check"}
    second = {"id": "req-2", "path": "/mnt/media", "include_files": False, "purpose": "share_check"}

    try:
        runtime._handle_poll({"fs": [first]}, stop)
        _wait(first_started)
        _wait(slots.released)
        assert slots.release_count == 1
        assert posts == []

        runtime._handle_poll({"fs": [second]}, stop)
        _wait(second_sent)
        assert posts == [("/worker/fs-requests/req-2/result", {"result": {"ok": True}})]
        assert slots.release_count == 2
    finally:
        release_first.set()
        if first_started.is_set():
            _wait(first_finished)
            _wait_for_fs_listing_threads()

    assert posts == [("/worker/fs-requests/req-2/result", {"result": {"ok": True}})]
    assert slots.release_count == 2


def test_stop_during_listing_wait_suppresses_post_and_releases_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listing_started = threading.Event()
    release_listing = threading.Event()
    listing_finished = threading.Event()
    process_finished = threading.Event()
    posts: list[Any] = []
    runtime = _runtime()
    slots = _ReleaseTrackingSemaphore()
    monkeypatch.setattr(runtime, "_fs_listing_semaphore", slots)
    monkeypatch.setattr(worker_runtime, "fs_listing_slot_timeout_s", 1.0)
    stop = threading.Event()
    process = runtime._process_fs_request

    def track_process(*args: Any) -> None:
        try:
            process(*args)
        finally:
            process_finished.set()

    def list_local(_path: str, _include_files: bool) -> dict[str, bool]:
        listing_started.set()
        assert release_listing.wait(5), "Test hat die Auflistung nicht freigegeben"
        listing_finished.set()
        return {"late": True}

    monkeypatch.setattr(fs_listing, "list_local", list_local)
    monkeypatch.setattr(runtime, "_process_fs_request", track_process)
    runtime._post = lambda *args: posts.append(args) or (200, {})
    try:
        runtime._handle_poll({"fs": [{"id": "stopped", "path": "C:\\", "include_files": True}]}, stop)
        _wait(listing_started)
        stop.set()
        assert process_finished.wait(0.3)
        assert slots.release_count == 1
        assert posts == []
    finally:
        release_listing.set()

    _wait(listing_finished)
    _wait_for_fs_listing_threads()
    assert posts == []
    assert slots.release_count == 1



@pytest.mark.parametrize(
    ("purpose", "login_error", "expected"),
    [
        ("listing", ShareLoginDenied("srv"), "denied"),
        ("listing", ShareLoginFailed("srv", 1460), "unreadable"),
        ("share_check", ShareLoginDenied("srv"), "denied"),
        ("share_check", ShareLoginFailed("srv", 1460), "unreadable"),
    ],
)
def test_share_login_error_precedes_fs_access(
    purpose: str,
    login_error: Exception,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished = threading.Event()
    calls: list[tuple[str, str, str, threading.Event | None]] = []
    posts: list[dict[str, Any]] = []
    runtime = _runtime()

    def ensure_login(server: str, username: str, password: str, *, stop=None) -> None:
        calls.append((server, username, password, stop))
        raise login_error

    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: False)
    monkeypatch.setattr(worker_runtime, "ensure_login", ensure_login)
    monkeypatch.setattr(fs_listing, "list_local", lambda *_: pytest.fail("listing started before login"))
    monkeypatch.setattr(fs_listing, "check_folder", lambda *_: pytest.fail("share check started before login"))
    runtime._post = lambda _path, payload, _timeout: posts.append(dict(payload)) or finished.set() or (200, {})

    runtime._handle_poll({"fs": [{
        "id": "req", "path": r"\\srv\media", "include_files": False, "purpose": purpose,
        "credentials": [{"server": "srv", "username": "alice", "password": "fs-secret"}],
    }]}, threading.Event())
    _wait(finished)

    assert len(calls) == 1
    assert calls[0][:3] == ("srv", "alice", "fs-secret")
    assert calls[0][3] is not None
    assert posts == [{"error": expected}]


def test_stop_during_share_login_suppresses_fs_access_and_result(monkeypatch: pytest.MonkeyPatch) -> None:
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    posts: list[dict[str, Any]] = []
    listing_calls: list[str] = []
    runtime = _runtime()
    stop = threading.Event()
    processor = runtime._process_fs_request

    def ensure_login(*_args: Any, **_kwargs: Any) -> None:
        entered.set()
        assert release.wait(3), "Test hat die Anmeldung nicht freigegeben"

    def list_local(path: str, _include_files: bool) -> dict[str, Any]:
        listing_calls.append(path)
        return {}

    def tracked_process(*args: Any) -> None:
        try:
            processor(*args)
        finally:
            finished.set()

    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: False)
    monkeypatch.setattr(worker_runtime, "ensure_login", ensure_login)
    monkeypatch.setattr(fs_listing, "list_local", list_local)
    monkeypatch.setattr(runtime, "_process_fs_request", tracked_process)
    runtime._post = lambda _path, payload, _timeout: posts.append(dict(payload)) or (200, {})
    runtime._handle_poll({"fs": [{
        "id": "req", "path": r"\\srv\media", "include_files": True,
        "credentials": [{"server": "srv", "username": "alice", "password": "fs-secret"}],
    }]}, stop)
    assert entered.wait(1)
    stop.set()
    release.set()
    _wait(finished)
    assert listing_calls == []
    assert posts == []
