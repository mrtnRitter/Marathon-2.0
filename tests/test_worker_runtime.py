from __future__ import annotations

import os
import platform
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

import pytest

from marathon.modules._job import JobStopped
from marathon.worker.__main__ import main
from marathon.worker.runtime import WorkerRuntime
from worker_runtime_helpers import WorkerTestServer, server, job, stop_runtime, wait_until
from worker_module_host_helpers import host_command, start_runtime


def test_requests_use_api_prefix(server: WorkerTestServer) -> None:
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/register")))
        assert server.requests[0]["path"] == "/api/v1/worker/register"
    finally:
        stop_runtime(stop, thread)


def test_register_retries_until_server_answers(server: WorkerTestServer) -> None:
    attempts = 0

    def register(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal attempts
        attempts += 1
        return (503, {}) if attempts <= 2 else (200, {"poll_timeout_s": 1})

    server.routes["register"] = register
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/poll")))
        assert len(server.matching("/register")) == 3
    finally:
        stop_runtime(stop, thread)


def test_poll_never_answers_stop_is_prompt(server: WorkerTestServer) -> None:
    entered = threading.Event()

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        entered.set()
        threading.Event().wait(30)
        return 200, {"jobs": [], "cancel": []}

    server.routes["poll"] = poll
    stop, thread, result = start_runtime(server)
    assert entered.wait(1)
    started = time.monotonic()
    stop.set()
    thread.join(1.5)
    assert not thread.is_alive()
    assert time.monotonic() - started < 2
    assert result == [0]


def test_stop_during_registration_is_prompt(server: WorkerTestServer) -> None:
    entered = threading.Event()
    release = threading.Event()

    def register(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        entered.set()
        release.wait(5)
        return 200, {"poll_timeout_s": 1}

    server.routes["register"] = register
    stop, thread, result = start_runtime(server)
    try:
        assert entered.wait(1)
        stop.set()
        thread.join(1.5)
        assert not thread.is_alive()
        assert result == [0]
    finally:
        release.set()
        stop_runtime(stop, thread)


def test_poll_server_error_retries_without_register(server: WorkerTestServer) -> None:
    polls = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal polls
        polls += 1
        return (500, {}) if polls <= 2 else (200, {"jobs": [], "cancel": []})

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: len(server.matching("/poll")) >= 3)
        assert len(server.matching("/register")) == 1
    finally:
        stop_runtime(stop, thread)


def test_poll_404_reregisters(server: WorkerTestServer) -> None:
    polls = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal polls
        polls += 1
        return (404, {"detail": "Worker unbekannt"}) if polls == 1 else (200, {"jobs": [], "cancel": []})

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: len(server.matching("/register")) >= 2)
        assert len(server.matching("/register")) == 2
    finally:
        stop_runtime(stop, thread)


def test_unauthorized_returns_3(server: WorkerTestServer) -> None:
    server.routes["register"] = lambda _: (401, {"detail": "Worker-Token ungültig"})
    runtime = WorkerRuntime(server.url, "token", "w", "W", (), request_timeout_s=0.2)
    assert runtime.run(threading.Event()) == 3


def test_poll_unauthorized_returns_3(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (401, {"detail": "Worker-Token ungültig"})
    stop, thread, result = start_runtime(server)
    thread.join(1)
    assert not thread.is_alive()
    assert result == [3]
    assert len(server.matching("/register")) == 1


def test_stop_during_result_retry_is_prompt(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    first_result = threading.Event()
    def reject_result(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        first_result.set()
        return 500, {}

    server.routes["result"] = reject_result
    stop, thread, result = start_runtime(server, settings={"output": "success"})
    try:
        assert first_result.wait(1)
        stop.set()
        thread.join(1.5)
        assert not thread.is_alive()
        assert result == [0]
        assert len(server.matching("/result")) <= 2
    finally:
        stop_runtime(stop, thread)


def test_result_retried_until_accepted(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    results = 0

    def result(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal results
        results += 1
        return (500, {}) if results <= 2 else (200, {"accepted": True})

    server.routes["result"] = result
    stop, thread, _ = start_runtime(server, settings={"output": "success"})
    try:
        assert wait_until(lambda: len(server.matching("/result")) == 3)
        assert len(server.matching("/result")) == 3
    finally:
        stop_runtime(stop, thread)


def test_shutdown_reports_cancel_and_returns(server: WorkerTestServer, tmp_path: Path) -> None:
    marker = tmp_path / "started"
    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, result = start_runtime(server, settings={"test_mode": "hang", "marker": str(marker)})
    assert wait_until(marker.exists)
    stop.set()
    thread.join(1.5)
    assert not thread.is_alive()
    assert result == [0]
    assert wait_until(lambda: bool(server.matching("/result")), 0.5)
    assert server.matching("/result")[0]["payload"]["outcome"] == "cancelled"
    assert len(server.matching("/result")) == 1


def test_main_requires_token(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.delenv("MARATHON_WORKER_TOKEN", raising=False)
    assert main(["--server", "https://127.0.0.1:9", "--worker-id", "w", "--name", "W"]) == 2
    assert "MARATHON_WORKER_TOKEN fehlt" in caplog.text


def test_cli_exits_on_stdin_eof() -> None:
    environment = os.environ.copy()
    environment["MARATHON_WORKER_TOKEN"] = "token"
    process = subprocess.Popen(
        [
            sys.executable, "-m", "marathon.worker", "--server", "https://127.0.0.1:9",
            "--worker-id", "w", "--name", "W", "--exit-on-stdin-eof",
        ],
        cwd=Path(__file__).parents[1],
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdin is not None
    process.stdin.close()
    try:
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=2)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()


def test_register_uses_protocol_3_without_max_parallel(server: WorkerTestServer) -> None:
    stop, thread, _ = start_runtime(server)
    try:
        assert wait_until(lambda: bool(server.matching("/register")))
        payload = server.matching("/register")[0]["payload"]
        assert payload["protocol"] == 3
        assert payload["platform"] == platform.system()
        assert "max_parallel" not in payload
    finally:
        stop_runtime(stop, thread)


def test_poll_sends_only_the_last_poll_status(server: WorkerTestServer) -> None:
    second_poll = threading.Event()
    polls: list[dict[str, Any]] = []

    def poll(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        polls.append(payload)
        if len(polls) == 1:
            return 200, {"jobs": [], "cancel": [], "status": "paused", "approved": False}
        second_poll.set()
        return 200, {"jobs": [], "cancel": [], "status": "paused", "approved": False}

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server)
    try:
        assert second_poll.wait(2)
        assert "known_status" not in polls[0]
        assert "known_approved" not in polls[0]
        assert polls[1]["known_status"] == "paused"
        assert polls[1]["known_approved"] is False
    finally:
        stop_runtime(stop, thread)


def test_job_start_and_finish_publish_running_status(server: WorkerTestServer) -> None:
    started = threading.Event()
    finished = threading.Event()
    observed: list[int] = []

    def on_status(state: dict[str, Any]) -> None:
        running = state["running"]
        observed.append(running)
        if running == 1:
            started.set()
        elif running == 0:
            finished.set()

    runtime = WorkerRuntime(
        server.url, "token", "w", "W", (), request_timeout_s=0.2, on_status=on_status,
    )
    stop = threading.Event()
    runtime._stop = stop
    runtime._job_result = lambda *args, **kwargs: {}
    runtime._send_result = lambda *args, **kwargs: None
    runtime._start_callback_thread()
    try:
        assert runtime._start_job(job(), stop) == (None, True)
        assert started.wait(2)
        assert finished.wait(2)
        assert observed[:2] == [1, 0]
    finally:
        runtime._shutdown(stop)
        runtime._stop_callback_thread()


def test_status_callback_failure_does_not_stop_runtime(server: WorkerTestServer) -> None:
    callback_count = 0
    recovered = threading.Event()

    def on_status(_state: dict[str, Any]) -> None:
        nonlocal callback_count
        callback_count += 1
        if callback_count == 1:
            raise RuntimeError("callback failure")
        recovered.set()

    stop, thread, _ = start_runtime(server, on_status=on_status)
    try:
        assert recovered.wait(2)
        assert thread.is_alive()
        assert server.matching("/poll")
    finally:
        stop_runtime(stop, thread)


def test_stop_during_hanging_poll_drops_late_status(server: WorkerTestServer) -> None:
    entered = threading.Event()
    release = threading.Event()
    after_stop = threading.Event()
    callback_seen = threading.Event()
    stop_holder: list[threading.Event] = []

    def poll(_payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        entered.set()
        release.wait(5)
        return 200, {"jobs": [], "cancel": [], "status": "late", "approved": False}

    def on_status(_state: dict[str, Any]) -> None:
        callback_seen.set()
        if stop_holder and stop_holder[0].is_set():
            after_stop.set()

    server.routes["poll"] = poll
    stop, thread, result = start_runtime(server, on_status=on_status)
    stop_holder.append(stop)
    try:
        assert callback_seen.wait(1)
        assert entered.wait(1)
        stop.set()
        thread.join(1.5)
        assert not thread.is_alive()
        assert result == [0]
        release.set()
        assert not after_stop.wait(0.1)
    finally:
        release.set()
        stop_runtime(stop, thread)


def test_preserved_status_callbacks_stay_bounded_and_survive_poll_status() -> None:
    entered = threading.Event()
    release = threading.Event()
    observed_condition = threading.Condition()
    observed: list[int] = []

    def on_status(state: dict[str, Any]) -> None:
        running = state["running"]
        with observed_condition:
            observed.append(running)
            observed_condition.notify_all()
        if running == -1:
            entered.set()
            release.wait(2)

    runtime = WorkerRuntime("http://127.0.0.1", "token", "w", "W", (), on_status=on_status)
    runtime._start_callback_thread()
    runtime._enqueue_callback("status", {"running": -1})
    try:
        assert entered.wait(1)
        for running in [1, 0] * 100:
            runtime._enqueue_callback("status", {"running": running}, preserve_status=True)
        with runtime._callback_condition:
            queued_statuses = [
                item for item in runtime._callback_queue
                if item is not None and item[0] in ("status", "preserved_status")
            ]
        assert len(queued_statuses) <= 2

        runtime._enqueue_callback("status", {"running": 7})
        release.set()
        with observed_condition:
            assert observed_condition.wait_for(lambda: len(observed) >= 4, timeout=2)
        assert observed[1:3] == [1, 0]
        assert observed[3] == 7
    finally:
        release.set()
        runtime._stop.set()
        runtime._stop_callback_thread()
