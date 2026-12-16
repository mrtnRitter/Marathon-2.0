from __future__ import annotations

import json
import logging
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed
from marathon.common.share_mount import ShareMountUnavailable
from marathon.modules._job import JobStopped, ModuleResult, SpawnedAsset
import marathon.worker.runtime as worker_runtime
from marathon.worker.runtime import WorkerRuntime
from worker_runtime_helpers import WorkerTestServer, server, job, stop_runtime, wait_until
from worker_module_host_helpers import host_command, start_runtime


def protocol3_job(job_id: str, assets: list[dict[str, str]]) -> dict[str, Any]:
    return {"job_id": job_id, "type_id": "x", "settings": {}, "assets": assets}

def asset_result_requests(server: WorkerTestServer) -> list[dict[str, Any]]:
    return [request for request in server.requests if "/assets/" in request["path"] and request["path"].endswith("/result")]

def offer_jobs(server: WorkerTestServer, jobs: list[dict[str, Any]]) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": jobs, "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})


def test_runs_job_and_reports_result(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server, settings={"output": "success", "log": ["ok"], "asset_path": "/renamed"})
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        requests = server.requests
        start_index = next(i for i, item in enumerate(requests) if item["path"].endswith("/start"))
        result_index = next(i for i, item in enumerate(requests) if item["path"].endswith("/result"))
        assert start_index < result_index
        result = requests[result_index]
        assert result["payload"] == {
            "worker_id": "w", "outcome": "result", "output": "success", "log": ["ok"],
            "asset_path": "/renamed", "spawned": [],
        }
        assert result["headers"].get("Authorization") == "Bearer token"
    finally:
        stop_runtime(stop, thread)


def test_unchanged_path_sends_none(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server, settings={"output": "success"})
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        assert server.matching("/result")[0]["payload"]["asset_path"] is None
    finally:
        stop_runtime(stop, thread)


def test_spawned_assets_are_reported(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server, settings={"output": "success", "asset_path": "/x", "spawned": [{"path": "/k", "output": "success", "log": ["Kopie"]}]})
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        assert server.matching("/result")[0]["payload"]["spawned"] == [
            {"path": "/k", "output": "success", "log": ["Kopie"]}
        ]
    finally:
        stop_runtime(stop, thread)


def test_start_conflict_skips_job(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []})
    server.routes["start"] = lambda _: (409, {})
    ran = threading.Event()
    stop, thread, _ = start_runtime(server, lambda _: ran.set())
    try:
        assert wait_until(lambda: len(server.matching("/start")) >= 1)
        threading.Event().wait(0.1)
        assert not ran.is_set()
        assert not server.matching("/result")
    finally:
        stop_runtime(stop, thread)


def test_cancel_sets_stop_event(server: WorkerTestServer, tmp_path: Path) -> None:
    marker = tmp_path / "started"
    polls = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal polls
        polls += 1
        if polls == 1:
            return 200, {"jobs": [job()], "cancel": []}
        if marker.exists():
            return 200, {"jobs": [], "cancel": ["j1"]}
        return 200, {"jobs": [], "cancel": []}

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, settings={"test_mode": "hang", "marker": str(marker)})
    try:
        assert wait_until(lambda: bool(server.matching("/result")), 1.8)
        payload = server.matching("/result")[0]["payload"]
        assert payload["outcome"] == "cancelled"
        assert "asset_path" not in payload
    finally:
        stop_runtime(stop, thread)


def test_repeated_cancel_does_not_hot_loop(server: WorkerTestServer, tmp_path: Path) -> None:
    marker = tmp_path / "started"
    polls_at_start = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        polls = len(server.matching("/poll"))
        if polls == 1:
            return 200, {"jobs": [job()], "cancel": ["j1"]}
        return 200, {"jobs": [], "cancel": ["j1"]}

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, settings={"test_mode": "sleep_return", "duration_s": 1.5, "marker": str(marker)})
    try:
        assert wait_until(marker.exists)
        polls_at_start = len(server.matching("/poll"))
        threading.Event().wait(1.5)
        polls = len(server.matching("/poll"))
        assert polls - polls_at_start <= 5
    finally:
        stop_runtime(stop, thread)


def test_module_exception_reports_error(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})

    stop, thread, _ = start_runtime(server, settings={"test_mode": "exception", "message": "kaputt"})
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert payload["outcome"] == "error"
        assert payload["error"] == "kaputt"
        assert "asset_path" not in payload
    finally:
        stop_runtime(stop, thread)


def test_unknown_type_reports_error(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job(type_id="missing")], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert payload["outcome"] == "error"
        assert payload["error"] == "Modultyp unbekannt: missing"
        assert "asset_path" not in payload
    finally:
        stop_runtime(stop, thread)


def test_only_one_job_runs_at_a_time(server: WorkerTestServer, tmp_path: Path) -> None:
    release_file = tmp_path / "release"
    marker = tmp_path / "started"
    served = False

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal served
        if not served:
            served = True
            return 200, {"jobs": [job("j1"), job("j2", path="/y")], "cancel": []}
        return 200, {"jobs": [], "cancel": []}

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, settings={"test_mode": "wait_file", "release_file": str(release_file), "marker": str(marker)})
    try:
        assert wait_until(marker.exists)
        threading.Event().wait(0.1)
        assert len(server.matching("/start")) == 1
        release_file.touch()
        assert wait_until(lambda: bool(server.matching("/result")))
        assert [item["path"].split("/")[-2] for item in server.matching("/start")] == ["j1"]
    finally:
        release_file.touch()
        stop_runtime(stop, thread)


def test_job_runs_assets_in_parallel_and_reports_each_result(server: WorkerTestServer, tmp_path: Path) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/one"}, {"id": "a2", "name": "two", "path": "/two"}]
    offer_jobs(server, [protocol3_job("j1", assets)])
    marker_dir = tmp_path / "started"
    stop, thread, _ = start_runtime(server, settings={"test_mode": "barrier", "marker_dir": str(marker_dir), "expected": 2})
    try:
        assert wait_until(lambda: len(asset_result_requests(server)) == 2)
        assert sorted(path.name for path in marker_dir.iterdir()) == ["one", "two"]
        assert {request["path"] for request in asset_result_requests(server)} == {
            "/api/v1/worker/jobs/j1/assets/a1/result", "/api/v1/worker/jobs/j1/assets/a2/result",
        }
    finally:
        stop_runtime(stop, thread)


def test_second_job_offer_is_ignored_while_job_runs(server: WorkerTestServer, tmp_path: Path) -> None:
    release_file = tmp_path / "release"
    marker = tmp_path / "started"
    server.routes["poll"] = lambda _: (200, {
        "jobs": [
            protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}]),
            protocol3_job("j2", [{"id": "a2", "name": "two", "path": "/two"}]),
        ], "cancel": [],
    })

    stop, thread, _ = start_runtime(server, settings={"test_mode": "wait_file", "release_file": str(release_file), "marker": str(marker)})
    try:
        assert wait_until(marker.exists)
        assert wait_until(lambda: len(server.matching("/start")) == 1)
        assert [request["path"] for request in server.matching("/start")] == ["/api/v1/worker/jobs/j1/start"]
    finally:
        release_file.touch()
        stop_runtime(stop, thread)


def test_cancel_cancels_each_running_asset(server: WorkerTestServer, tmp_path: Path) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/one"}, {"id": "a2", "name": "two", "path": "/two"}]
    marker_dir = tmp_path / "started"

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not server.matching("/start"):
            return 200, {"jobs": [protocol3_job("j1", assets)], "cancel": []}
        all_started = marker_dir.exists() and len(list(marker_dir.iterdir())) == 2
        return 200, {"jobs": [], "cancel": ["j1"] if all_started else []}

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, settings={"test_mode": "hang", "marker_dir": str(marker_dir)})
    try:
        assert wait_until(lambda: len(asset_result_requests(server)) == 2)
        assert [request["payload"]["outcome"] for request in asset_result_requests(server)] == ["cancelled", "cancelled"]
    finally:
        stop_runtime(stop, thread)


def test_asset_exception_does_not_prevent_other_result(server: WorkerTestServer) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/bad"}, {"id": "a2", "name": "two", "path": "/good"}]
    offer_jobs(server, [protocol3_job("j1", assets)])

    stop, thread, _ = start_runtime(server, settings={"test_mode": "per_asset_exception", "message": "kaputt", "output": "success"})
    try:
        assert wait_until(lambda: len(asset_result_requests(server)) == 2)
        results = {request["path"].split("/assets/")[1].split("/")[0]: request["payload"]["outcome"] for request in asset_result_requests(server)}
        assert results == {"a1": "error", "a2": "result"}
    finally:
        stop_runtime(stop, thread)


def test_failed_asset_result_send_does_not_block_other_asset(server: WorkerTestServer) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/one"}, {"id": "a2", "name": "two", "path": "/two"}]
    send_one_started = threading.Event()
    release_send_one = threading.Event()
    send_two_accepted = threading.Event()
    server.routes["poll"] = lambda _: (200, {"jobs": [protocol3_job("j1", assets)] if not server.matching("/start") else [], "cancel": []})

    def result_route(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if payload.get("output") == "/one":
            send_one_started.set()
            release_send_one.wait(2)
            return 500, {}
        send_two_accepted.set()
        return 200, {}

    server.routes["result"] = result_route
    stop, thread, _ = start_runtime(server, lambda module_job: ModuleResult(module_job.asset_path))
    try:
        assert send_one_started.wait(1)
        assert send_two_accepted.wait(1)
        assert wait_until(lambda: any(request["payload"].get("running") == ["j1"] for request in server.matching("/poll")))
        assert any(request["payload"].get("output") == "/one" for request in asset_result_requests(server))
        assert any(request["payload"].get("output") == "/two" for request in asset_result_requests(server))
    finally:
        release_send_one.set()
        stop_runtime(stop, thread)


def test_job_without_assets_is_not_started(server: WorkerTestServer) -> None:
    offer_jobs(server, [protocol3_job("j1", [])])
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: len(server.matching("/poll")) >= 1)
        assert not server.matching("/start")
    finally:
        stop_runtime(stop, thread)


def test_shutdown_does_not_wait_for_unresponsive_asset(server: WorkerTestServer, tmp_path: Path) -> None:
    marker = tmp_path / "started"
    offer_jobs(server, [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/hang"}])])

    stop, thread, _ = start_runtime(server, settings={"test_mode": "hang", "marker": str(marker)})
    assert wait_until(marker.exists)
    began = time.monotonic()
    stop_runtime(stop, thread, timeout=0.8)
    assert time.monotonic() - began < 0.8


def test_dev_registration_rejection_reports_status_and_retries(server: WorkerTestServer) -> None:
    detail = "Dev-Server nimmt keine Worker-Clients an"
    register_attempts = 0
    poll_attempts = 0
    states: list[dict[str, Any]] = []

    def register(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal register_attempts
        register_attempts += 1
        if register_attempts == 1:
            return 403, {"detail": detail}
        return 200, {"poll_timeout_s": 1}

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal poll_attempts
        poll_attempts += 1
        if poll_attempts == 1:
            return 403, {"detail": detail}
        return 200, {"jobs": [], "cancel": []}

    server.routes["register"] = register
    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, on_status=states.append)
    try:
        assert wait_until(lambda: register_attempts >= 2 and poll_attempts >= 2)
        assert register_attempts == 2
        assert not server.matching("/start")
        assert any(state.get("rejected") == detail for state in states)
    finally:
        stop_runtime(stop, thread)


@pytest.mark.parametrize("failure_status", [None, 503])
def test_result_connection_and_server_errors_retry_past_deadline(failure_status: int | None) -> None:
    runtime = WorkerRuntime(
        "http://localhost", "token", "w", "W", (), result_retry_s=0.01, result_deadline_s=0.2
    )
    attempts: list[float] = []
    started = time.monotonic()

    def post(_path: str, _payload: Any, _timeout_s: float) -> tuple[int | None, dict[str, Any]]:
        attempts.append(time.monotonic())
        if attempts[-1] - started < 0.27:
            return failure_status, {}
        return 200, {}

    runtime._post = post
    runtime._send_result(SimpleNamespace(job_id="j1"), "a1", {})

    assert attempts[-1] - started >= 0.27
    assert len(attempts) > 1


def test_stop_during_unavailable_result_retry_is_prompt() -> None:
    runtime = WorkerRuntime(
        "http://localhost", "token", "w", "W", (), result_retry_s=0.01, result_deadline_s=0.2
    )
    third_attempt = threading.Event()
    attempts = 0

    def post(_path: str, _payload: Any, _timeout_s: float) -> tuple[int | None, dict[str, Any]]:
        nonlocal attempts
        attempts += 1
        if attempts == 3:
            third_attempt.set()
        return None, {}

    runtime._post = post
    thread = threading.Thread(
        target=runtime._send_result, args=(SimpleNamespace(job_id="j1"), "a1", {}), daemon=True
    )
    thread.start()
    assert third_attempt.wait(1)
    stopped_at = time.monotonic()
    runtime._stop.set()
    thread.join(0.9)

    assert not thread.is_alive()
    assert time.monotonic() - stopped_at < 1
    assert attempts <= 4


def test_conflict_result_retries_only_until_deadline() -> None:
    runtime = WorkerRuntime(
        "http://localhost", "token", "w", "W", (), result_retry_s=0.01, result_deadline_s=0.2
    )
    attempts = 0

    def post(_path: str, _payload: Any, _timeout_s: float) -> tuple[int, dict[str, Any]]:
        nonlocal attempts
        attempts += 1
        return 409, {}

    runtime._post = post
    started = time.monotonic()
    runtime._send_result(SimpleNamespace(job_id="j1"), "a1", {})
    elapsed = time.monotonic() - started

    assert 0.18 <= elapsed < 1
    assert attempts > 1


@pytest.mark.parametrize(
    "host_source, expected_error",
    [
        ("import sys; sys.stdin.readline(); sys.stderr.write('host crashed\\n')", "Modul-Host beendet ohne Ergebnis: host crashed"),
        ("import sys; sys.stdin.readline(); print('not-json')", "Modul-Host beendet ohne Ergebnis: 0"),
        ("import sys; sys.stdin.readline(); print('{\"result\":{}}')", "Modul-Host beendet ohne Ergebnis: 0"),
    ],
)
def test_host_without_valid_result_is_retryable(host_source: str, expected_error: str) -> None:
    import sys

    runtime = WorkerRuntime(
        "https://localhost", "token", "w", "W", (),
        host_command=lambda: [sys.executable, "-c", host_source],
    )
    payload = runtime._job_result("x", "/asset", {}, threading.Event())
    assert payload["outcome"] == "error"
    assert payload["retry"] is True
    assert payload["error"] == expected_error


def test_late_host_result_is_bounded_and_retryable() -> None:
    import sys

    runtime = WorkerRuntime(
        "https://localhost", "token", "w", "W", (),
        host_command=lambda: [sys.executable, "-c", "import sys,time; sys.stdin.readline(); time.sleep(.2); print('{\"result\":{\"outcome\":\"result\"}}')"],
    )
    runtime.host_start_timeout_s = 0.05
    runtime.host_kill_wait_s = 0.1
    started = time.monotonic()
    payload = runtime._job_result("x", "/asset", {}, threading.Event())
    assert time.monotonic() - started < 1
    assert payload["outcome"] == "error" and payload["retry"] is True


def test_hanging_host_stop_kills_its_child_process(server: WorkerTestServer, tmp_path: Path) -> None:
    import os

    if os.name == "nt":
        pytest.skip("POSIX-Kindprozessprüfung")
    marker = tmp_path / "started"
    child_pid_file = tmp_path / "child.pid"
    offer_jobs(server, [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/tree"}])])
    stop, thread, _ = start_runtime(
        server,
        settings={"test_mode": "tree_ignore", "marker": str(marker), "child_pid_file": str(child_pid_file)},
        host_stop_grace_s=0.15,
        host_kill_wait_s=0.15,
    )
    assert wait_until(child_pid_file.exists)
    started = time.monotonic()
    stop.set()
    thread.join(1.5)
    assert not thread.is_alive()
    assert time.monotonic() - started < 1.5
    assert server.matching("/result")[0]["payload"]["outcome"] == "cancelled"
    pid = int(child_pid_file.read_text(encoding="ascii"))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        pass
    else:
        proc_stat = Path(f"/proc/{pid}/stat")
        assert proc_stat.exists() and proc_stat.read_text().split()[2] == "Z"


def test_progress_post_is_background_and_contains_module_values(server: WorkerTestServer, tmp_path: Path) -> None:
    from threading import Event

    progress_started = Event()
    release_progress = Event()
    payloads: list[dict[str, Any]] = []

    def slow_progress(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        payloads.append(payload)
        progress_started.set()
        release_progress.wait(2)
        return 200, {"cancel": False}

    server.routes["other"] = slow_progress
    offer_jobs(server, [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}])])
    settings = {
        "test_mode": "progress",
        "progress": [{"done": 0.7, "rate": 2.5, "unit": "MB/s", "eta_s": 3}],
        "report": {"checks": ["ok"]},
    }
    stop, thread, _ = start_runtime(server, settings=settings)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        assert progress_started.wait(1)
        result = server.matching("/result")[0]["payload"]
        assert result["report"] == {"checks": ["ok"]}
        assert result["rate"] == 2.5 and result["rate_unit"] == "MB/s"
        assert payloads[0] == {
            "worker_id": "w", "done": 0.7, "rate": 2.5, "unit": "MB/s", "eta_s": 3,
        }
        stop.set()
        thread.join(1)
        assert not thread.is_alive()
    finally:
        release_progress.set()
        stop_runtime(stop, thread)


def test_windows_process_tree_uses_taskkill_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    from marathon.worker import runtime as runtime_module

    calls: list[tuple[list[str], dict[str, Any]]] = []
    monkeypatch.setattr(runtime_module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(
        runtime_module.subprocess, "run",
        lambda command, **kwargs: calls.append((command, kwargs)) or SimpleNamespace(returncode=0),
    )
    process = SimpleNamespace(pid=1234, terminate=lambda: pytest.fail("Host allein beenden reicht nicht"))
    runtime_module._terminate_process_tree(process, force=False)
    runtime_module._terminate_process_tree(process, force=True)

    assert [call[0] for call in calls] == [
        ["taskkill", "/PID", "1234", "/T"],
        ["taskkill", "/PID", "1234", "/T", "/F"],
    ]
    assert all(call[1]["timeout"] == runtime_module.taskkill_timeout_s for call in calls)


def test_posix_process_tree_uses_term_then_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    from marathon.worker import runtime as runtime_module

    signals: list[tuple[int, int]] = []
    monkeypatch.setattr(runtime_module, "os", SimpleNamespace(name="posix", killpg=lambda pgid, sig: signals.append((pgid, sig))))
    process = SimpleNamespace(pid=4321)
    runtime_module._terminate_process_tree(process, force=False)
    runtime_module._terminate_process_tree(process, force=True)
    assert signals == [(4321, runtime_module.signal.SIGTERM), (4321, runtime_module.signal.SIGKILL)]


@pytest.mark.parametrize("failure", ["nonzero", "timeout", "launch"])
def test_windows_process_tree_falls_back_to_host_kill(
    monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    from types import SimpleNamespace
    from marathon.worker import runtime as runtime_module

    killed: list[bool] = []
    monkeypatch.setattr(runtime_module, "os", SimpleNamespace(name="nt"))

    def fail_taskkill(command: list[str], **kwargs: Any) -> Any:
        if failure == "timeout":
            raise runtime_module.subprocess.TimeoutExpired(command, kwargs["timeout"])
        if failure == "launch":
            raise OSError("taskkill fehlt")
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(runtime_module.subprocess, "run", fail_taskkill)
    process = SimpleNamespace(pid=1234, kill=lambda: killed.append(True))
    runtime_module._terminate_process_tree(process, force=True)
    assert killed == [True]



def test_stop_during_blocked_tool_resolution_is_prompt() -> None:
    runtime = WorkerRuntime("https://localhost", "token", "w", "W", (), host_command=host_command)
    resolver_started = threading.Event()
    resolver_release = threading.Event()
    resolver_finished = threading.Event()
    stop = threading.Event()
    results: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def resolve_tool(_: str) -> Path:
        resolver_started.set()
        try:
            resolver_release.wait()
            return Path("/tools/ffmpeg")
        finally:
            resolver_finished.set()

    runtime.tool_path = resolve_tool

    def run_host() -> None:
        try:
            results.append(runtime._job_result("x", "/asset", {"test_mode": "tool"}, stop))
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=run_host, daemon=True)
    worker.start()
    try:
        assert resolver_started.wait(1)
        stop.set()
        worker.join(2)
        assert not worker.is_alive()
        assert results == [{"worker_id": "w", "outcome": "cancelled"}]
    finally:
        resolver_release.set()
        assert resolver_finished.wait(1)
        worker.join(1)
    assert not errors


def test_progress_throttles_replaces_pending_and_aggregates() -> None:
    from marathon.worker import runtime as runtime_module

    first_started = threading.Event()
    release_first = threading.Event()
    second_sent = threading.Event()
    calls: list[tuple[float, dict[str, Any]]] = []
    runtime = WorkerRuntime("http://localhost", "token", "w", "worker", [], request_timeout_s=1)
    state = runtime_module._RunningJob(job_id="j1")

    def post(_path: str, payload: dict[str, Any], _timeout: float) -> tuple[int, dict[str, Any]]:
        calls.append((time.monotonic(), dict(payload)))
        if len(calls) == 1:
            first_started.set()
            release_first.wait(2)
        elif len(calls) == 2:
            second_sent.set()
        return 200, {}

    runtime._post = post
    runtime._queue_progress(state, "a1", {"done": 0.2, "rate": 1, "unit": "MB/s", "eta_s": 4})
    try:
        assert first_started.wait(1)
        runtime._queue_progress(state, "a1", {"done": 0.4, "rate": 2, "unit": "MB/s", "eta_s": 3})
        runtime._queue_progress(state, "a2", {"done": 0.9, "rate": 4, "unit": "MB/s", "eta_s": 10})
        release_first.set()
        assert second_sent.wait(2)
        runtime._stop_progress(state)
        assert len(calls) == 2
        assert calls[1][0] - calls[0][0] >= 0.95
        assert calls[1][1] == {
            "worker_id": "w", "done": 0.65, "rate": 6.0, "unit": "MB/s", "eta_s": 10,
        }
    finally:
        release_first.set()
        runtime._stop_progress(state)


def test_stopping_progress_does_not_wait_for_inflight_request() -> None:
    from marathon.worker import runtime as runtime_module

    request_started = threading.Event()
    release_request = threading.Event()
    runtime = WorkerRuntime("http://localhost", "token", "w", "worker", [], request_timeout_s=1)
    state = runtime_module._RunningJob(job_id="j1")

    def hanging_post(_path: str, _payload: dict[str, Any], _timeout: float) -> tuple[int, dict[str, Any]]:
        request_started.set()
        release_request.wait(5)
        return 200, {}

    runtime._post = hanging_post
    runtime._queue_progress(state, "a1", {"done": 0.5})
    try:
        assert request_started.wait(1)
        started = time.monotonic()
        runtime._stop_progress(state)
        assert time.monotonic() - started < 0.1
        assert state.progress_pending is None
    finally:
        release_request.set()
        runtime._stop_progress(state)


def test_hanging_progress_request_does_not_delay_result_or_stop(server: WorkerTestServer) -> None:
    progress_started = threading.Event()
    release_progress = threading.Event()

    def hanging_progress(_payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        progress_started.set()
        release_progress.wait(5)
        return 200, {"cancel": False}

    server.routes["other"] = hanging_progress
    offer_jobs(server, [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}])])
    stop, thread, _runtime = start_runtime(server, settings={
        "test_mode": "progress", "progress": [{"done": 0.7, "rate": 2.5, "unit": "MB/s", "eta_s": 3}],
    })
    try:
        assert progress_started.wait(1)
        assert wait_until(lambda: bool(asset_result_requests(server)), timeout=1)
        assert not release_progress.is_set()
        stop.set()
        thread.join(1)
        assert not thread.is_alive()
        assert server.matching("/result")
    finally:
        release_progress.set()
        stop_runtime(stop, thread)


def test_progress_server_error_does_not_delay_asset_result(server: WorkerTestServer) -> None:
    progress_started = threading.Event()

    def progress_failure(_payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        progress_started.set()
        return 503, {}

    server.routes["other"] = progress_failure
    offer_jobs(server, [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}])])
    stop, thread, _runtime = start_runtime(server, settings={
        "test_mode": "progress", "progress": [{"done": 0.7, "rate": 2.5, "unit": "MB/s", "eta_s": 3}],
    })
    try:
        assert wait_until(lambda: bool(asset_result_requests(server)))
        assert progress_started.wait(1)
        assert asset_result_requests(server)[0]["payload"]["outcome"] == "result"
    finally:
        stop_runtime(stop, thread)




@pytest.mark.parametrize(
    ("login_error", "retry"),
    [
        (ShareLoginDenied("srv"), False),
        (ShareLoginFailed("srv", 1460), True),
        (ShareMountUnavailable("srv", "cifs-utils fehlt"), True),
    ],
)
def test_share_login_errors_fail_asset_before_host(
    server: WorkerTestServer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    login_error: Exception,
    retry: bool,
) -> None:
    use_mounts = isinstance(login_error, ShareMountUnavailable)
    credential = {"server": "srv", "username": "alice", "password": "login-secret"}
    if use_mounts:
        credential["shares"] = ["media"]
    host_marker = tmp_path / "host-started"
    server.routes["poll"] = lambda _: (
        200,
        {"jobs": [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}]) | {
            "credentials": [credential],
        }], "cancel": []},
    ) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})

    def reject_share_access(*_args: Any, **_kwargs: Any) -> None:
        raise login_error

    host_source = (
        f"import pathlib; pathlib.Path({str(host_marker)!r}).write_text('started'); "
        "print('{\"result\":{\"outcome\":\"result\"}}')"
    )
    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: use_mounts, raising=False)
    if use_mounts:
        monkeypatch.setattr(worker_runtime, "ensure_mount", reject_share_access, raising=False)
        monkeypatch.setattr(worker_runtime, "ensure_login", lambda *args, **kwargs: None)
    else:
        monkeypatch.setattr(worker_runtime, "ensure_login", reject_share_access)
    stop, thread, _ = start_runtime(
        server, settings={}, host_command_factory=lambda: [sys.executable, "-c", host_source]
    )
    try:
        assert wait_until(lambda: len(asset_result_requests(server)) == 1)
        result = asset_result_requests(server)[0]["payload"]
        assert result["outcome"] == "error"
        assert result["error"] == str(login_error)
        if retry:
            assert result["retry"] is True
        else:
            assert "retry" not in result
        assert not host_marker.exists()
    finally:
        stop_runtime(stop, thread)


@pytest.mark.parametrize("use_mounts", [False, True])
def test_login_precedes_host_and_password_is_not_logged_or_sent_to_stdin(
    server: WorkerTestServer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    use_mounts: bool,
) -> None:
    login_marker = tmp_path / "login-complete"
    host_marker = tmp_path / "host-started-after-login"
    stdin_file = tmp_path / "host-stdin"
    secret = "host-secret-value"
    credential = {"server": "srv", "username": "alice", "password": secret}
    if use_mounts:
        credential["shares"] = ["media"]
    server.routes["poll"] = lambda _: (
        200,
        {"jobs": [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}]) | {
            "credentials": [credential],
        }], "cancel": []},
    ) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})

    def record_access(server_name: str, username: str, password: str, *, stop: threading.Event) -> None:
        assert (server_name, username, password) == ("srv", "alice", secret)
        assert stop is not None and not stop.is_set()
        login_marker.write_text("done", encoding="utf-8")

    def ensure_mount(server_name: str, share: str, username: str, password: str, *, stop: threading.Event) -> None:
        assert share == "media"
        record_access(server_name, username, password, stop=stop)

    host_source = (
        "import json, pathlib, sys; "
        f"line = sys.stdin.readline(); pathlib.Path({str(stdin_file)!r}).write_text(line); "
        f"pathlib.Path({str(host_marker)!r}).write_text(str(pathlib.Path({str(login_marker)!r}).exists())); "
        "print(json.dumps({'result': {'outcome': 'result'}}))"
    )
    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: use_mounts)
    if use_mounts:
        monkeypatch.setattr(worker_runtime, "ensure_login", lambda *args, **kwargs: pytest.fail("unexpected Windows login"))
    else:
        monkeypatch.setattr(worker_runtime, "ensure_login", record_access)
    monkeypatch.setattr(worker_runtime, "ensure_mount", ensure_mount)
    with caplog.at_level(logging.DEBUG):
        stop, thread, _ = start_runtime(
            server, settings={}, host_command_factory=lambda: [sys.executable, "-c", host_source]
        )
        try:
            assert wait_until(lambda: len(asset_result_requests(server)) == 1)
            assert host_marker.read_text(encoding="utf-8") == "True"
            host_input = json.loads(stdin_file.read_text(encoding="utf-8"))
            assert "credentials" not in host_input
            assert secret not in stdin_file.read_text(encoding="utf-8")
            assert secret not in caplog.text
        finally:
            stop_runtime(stop, thread)


def test_hanging_share_login_does_not_block_poll_or_other_assets(
    server: WorkerTestServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assets = [
        {"id": "a1", "name": "one", "path": "/one"},
        {"id": "a2", "name": "two", "path": "/two"},
    ]
    credentials = [{"server": "srv", "username": "alice", "password": "hang-secret"}]
    login_started = threading.Event()
    release_login = threading.Event()
    blocked_stop: list[threading.Event] = []

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not server.matching("/start"):
            return 200, {"jobs": [{**protocol3_job("j1", assets), "credentials": credentials}], "cancel": []}
        completed_other_asset = any("/assets/a2/result" in item["path"] for item in server.matching("/result"))
        return 200, {"jobs": [], "cancel": ["j1"] if completed_other_asset else []}

    def ensure_login(*_args: Any, stop: threading.Event, **_kwargs: Any) -> None:
        if threading.current_thread().name.endswith("-a1"):
            blocked_stop.append(stop)
            login_started.set()
            assert release_login.wait(5), "Test hat die Anmeldung nicht freigegeben"

    server.routes["poll"] = poll
    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: False)
    monkeypatch.setattr(worker_runtime, "ensure_login", ensure_login)
    stop, thread, _ = start_runtime(server, settings={"output": "ok"}, host_command_factory=host_command)
    try:
        assert login_started.wait(2)
        assert wait_until(lambda: any("/assets/a2/result" in item["path"] for item in server.matching("/result")))
        poll_count = len(server.matching("/poll"))
        assert wait_until(lambda: len(server.matching("/poll")) > poll_count)
        assert wait_until(lambda: bool(blocked_stop) and blocked_stop[0].is_set())
        release_login.set()
        assert wait_until(lambda: any("/assets/a1/result" in item["path"] for item in server.matching("/result")))
        asset_one = next(item for item in asset_result_requests(server) if "/assets/a1/" in item["path"])
        assert asset_one["payload"]["outcome"] == "cancelled"
    finally:
        release_login.set()
        stop_runtime(stop, thread)



@pytest.mark.parametrize("use_mounts", [False, True])
def test_share_credentials_use_platform_access(monkeypatch: pytest.MonkeyPatch, use_mounts: bool) -> None:
    stop = threading.Event()
    mounts = []
    logins = []
    credentials = [
        None,
        {"server": "bad", "username": None, "password": "test-secret", "shares": ["bad"]},
        {"server": "srv", "username": "alice", "password": "test-secret", "shares": ["media", None, "archive"]},
        {"server": "legacy", "username": "bob", "password": "fixture-secret"},
    ]
    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: use_mounts)
    monkeypatch.setattr(worker_runtime, "ensure_mount", lambda *args, stop: mounts.append((args, stop)))
    monkeypatch.setattr(worker_runtime, "ensure_login", lambda *args, stop: logins.append((args, stop)))

    worker_runtime._ensure_share_logins(credentials, stop)

    if use_mounts:
        assert mounts == [(("srv", share, "alice", "test-secret"), stop) for share in ("media", "archive")]
        assert logins == []
    else:
        assert mounts == []
        assert logins == [(("srv", "alice", "test-secret"), stop), (("legacy", "bob", "fixture-secret"), stop)]


def test_stop_during_first_mount_skips_remaining_shares(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    entered_mount = threading.Event()
    exited_mount = threading.Event()
    mounts = []
    credentials = [{"server": "srv", "username": "alice", "password": "test-secret", "shares": ["media", "archive"]}]

    def mount(server: str, share: str, username: str, password: str, *, stop: threading.Event) -> None:
        mounts.append(share)
        entered_mount.set()
        if stop.wait(3):
            exited_mount.set()

    monkeypatch.setattr(worker_runtime, "_use_mounts", lambda: True)
    monkeypatch.setattr(worker_runtime, "ensure_mount", mount)
    monkeypatch.setattr(worker_runtime, "ensure_login", lambda *args, **kwargs: None)
    thread = threading.Thread(target=worker_runtime._ensure_share_logins, args=(credentials, stop), daemon=True)
    thread.start()
    try:
        assert entered_mount.wait(1)
    finally:
        stop.set()
        thread.join(1)
    assert exited_mount.is_set()
    assert not thread.is_alive()
    assert mounts == ["media"]
