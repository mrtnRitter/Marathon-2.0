from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from marathon.modules._job import JobStopped, ModuleResult, SpawnedAsset
from marathon.worker.runtime import WorkerRuntime
from worker_runtime_helpers import WorkerTestServer, server, job, start_runtime, stop_runtime, wait_until


def protocol3_job(job_id: str, assets: list[dict[str, str]]) -> dict[str, Any]:
    return {"job_id": job_id, "type_id": "x", "settings": {}, "assets": assets}

def asset_result_requests(server: WorkerTestServer) -> list[dict[str, Any]]:
    return [request for request in server.requests if "/assets/" in request["path"] and request["path"].endswith("/result")]

def offer_jobs(server: WorkerTestServer, jobs: list[dict[str, Any]]) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": jobs, "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})


def test_runs_job_and_reports_result(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server, lambda _: ModuleResult("success", ("ok",), "/renamed"))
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
    stop, thread, _ = start_runtime(server, lambda _: ModuleResult("success"))
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        assert server.matching("/result")[0]["payload"]["asset_path"] is None
    finally:
        stop_runtime(stop, thread)


def test_spawned_assets_are_reported(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server, lambda _: ModuleResult("success", (), "/x", (SpawnedAsset("/k", "success", ("Kopie",)),)))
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


def test_cancel_sets_stop_event(server: WorkerTestServer) -> None:
    module_started = threading.Event()
    polls = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal polls
        polls += 1
        if polls == 1:
            return 200, {"jobs": [job()], "cancel": []}
        if module_started.is_set():
            return 200, {"jobs": [], "cancel": ["j1"]}
        return 200, {"jobs": [], "cancel": []}

    def module(module_job: Any) -> None:
        module_started.set()
        module_job.stop.wait(1)
        raise JobStopped

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, module)
    try:
        assert wait_until(lambda: bool(server.matching("/result")), 1.8)
        payload = server.matching("/result")[0]["payload"]
        assert payload["outcome"] == "cancelled"
        assert "asset_path" not in payload
    finally:
        stop_runtime(stop, thread)


def test_repeated_cancel_does_not_hot_loop(server: WorkerTestServer) -> None:
    module_started = threading.Event()
    polls_at_start = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        polls = len(server.matching("/poll"))
        if polls == 1:
            return 200, {"jobs": [job()], "cancel": ["j1"]}
        return 200, {"jobs": [], "cancel": ["j1"]}

    def module(_: Any) -> ModuleResult:
        module_started.set()
        threading.Event().wait(1.5)
        return ModuleResult("success")

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, module)
    try:
        assert module_started.wait(1)
        polls_at_start = len(server.matching("/poll"))
        threading.Event().wait(1.5)
        polls = len(server.matching("/poll"))
        assert polls - polls_at_start <= 5
    finally:
        stop_runtime(stop, thread)


def test_module_exception_reports_error(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})

    def module(_: Any) -> None:
        raise ValueError("kaputt")

    stop, thread, _ = start_runtime(server, module)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert payload["outcome"] == "error"
        assert payload["error"] == "kaputt"
        assert "asset_path" not in payload
    finally:
        stop_runtime(stop, thread)


def test_unknown_type_reports_error(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job(type_id="x")], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server, resolve_module=lambda _: None)
    try:
        assert wait_until(lambda: bool(server.matching("/result")))
        payload = server.matching("/result")[0]["payload"]
        assert payload["outcome"] == "error"
        assert payload["error"] == "Modultyp unbekannt: x"
        assert "asset_path" not in payload
    finally:
        stop_runtime(stop, thread)


def test_only_one_job_runs_at_a_time(server: WorkerTestServer) -> None:
    released = threading.Event()
    module_started = threading.Event()
    served = False

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal served
        if not served:
            served = True
            return 200, {"jobs": [job("j1"), job("j2", path="/y")], "cancel": []}
        return 200, {"jobs": [], "cancel": []}

    def module(_: Any) -> ModuleResult:
        module_started.set()
        released.wait(1)
        return ModuleResult("success")

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, module)
    try:
        assert module_started.wait(1)
        threading.Event().wait(0.1)
        assert len(server.matching("/start")) == 1
        released.set()
        assert wait_until(lambda: bool(server.matching("/result")))
        assert [item["path"].split("/")[-2] for item in server.matching("/start")] == ["j1"]
    finally:
        released.set()
        stop_runtime(stop, thread)


def test_job_runs_assets_in_parallel_and_reports_each_result(server: WorkerTestServer) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/one"}, {"id": "a2", "name": "two", "path": "/two"}]
    offer_jobs(server, [protocol3_job("j1", assets)])
    both_running = threading.Barrier(2)
    paths: list[str] = []
    paths_lock = threading.Lock()

    def module(module_job: Any) -> ModuleResult:
        with paths_lock:
            paths.append(module_job.asset_path)
        both_running.wait(timeout=2)
        return ModuleResult(module_job.asset_path)

    stop, thread, _ = start_runtime(server, module)
    try:
        assert wait_until(lambda: len(asset_result_requests(server)) == 2)
        assert sorted(paths) == ["/one", "/two"]
        assert {request["path"] for request in asset_result_requests(server)} == {
            "/api/v1/worker/jobs/j1/assets/a1/result", "/api/v1/worker/jobs/j1/assets/a2/result",
        }
    finally:
        stop_runtime(stop, thread)


def test_second_job_offer_is_ignored_while_job_runs(server: WorkerTestServer) -> None:
    started = threading.Event()
    release = threading.Event()
    server.routes["poll"] = lambda _: (200, {
        "jobs": [
            protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/one"}]),
            protocol3_job("j2", [{"id": "a2", "name": "two", "path": "/two"}]),
        ], "cancel": [],
    })

    def module(_: Any) -> ModuleResult:
        started.set()
        release.wait(2)
        return ModuleResult("done")

    stop, thread, _ = start_runtime(server, module)
    try:
        assert started.wait(1)
        assert wait_until(lambda: len(server.matching("/start")) == 1)
        assert [request["path"] for request in server.matching("/start")] == ["/api/v1/worker/jobs/j1/start"]
    finally:
        release.set()
        stop_runtime(stop, thread)


def test_cancel_cancels_each_running_asset(server: WorkerTestServer) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/one"}, {"id": "a2", "name": "two", "path": "/two"}]
    both_running = threading.Event()
    started_count = 0
    started_lock = threading.Lock()

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not server.matching("/start"):
            return 200, {"jobs": [protocol3_job("j1", assets)], "cancel": []}
        return 200, {"jobs": [], "cancel": ["j1"] if both_running.is_set() else []}

    def module(module_job: Any) -> None:
        nonlocal started_count
        with started_lock:
            started_count += 1
            if started_count == 2:
                both_running.set()
        module_job.stop.wait(2)
        raise JobStopped

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, module)
    try:
        assert wait_until(lambda: len(asset_result_requests(server)) == 2)
        assert [request["payload"]["outcome"] for request in asset_result_requests(server)] == ["cancelled", "cancelled"]
    finally:
        stop_runtime(stop, thread)


def test_asset_exception_does_not_prevent_other_result(server: WorkerTestServer) -> None:
    assets = [{"id": "a1", "name": "one", "path": "/bad"}, {"id": "a2", "name": "two", "path": "/good"}]
    offer_jobs(server, [protocol3_job("j1", assets)])

    def module(module_job: Any) -> ModuleResult:
        if module_job.asset_path == "/bad":
            raise ValueError("kaputt")
        return ModuleResult("success")

    stop, thread, _ = start_runtime(server, module)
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


def test_shutdown_does_not_wait_for_unresponsive_asset(server: WorkerTestServer) -> None:
    started = threading.Event()
    offer_jobs(server, [protocol3_job("j1", [{"id": "a1", "name": "one", "path": "/hang"}])])

    def module(_: Any) -> None:
        started.set()
        threading.Event().wait()

    stop, thread, _ = start_runtime(server, module)
    assert started.wait(1)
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
