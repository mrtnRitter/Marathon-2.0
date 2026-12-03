from __future__ import annotations

import os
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
from worker_runtime_helpers import WorkerTestServer, server, job, start_runtime, stop_runtime, wait_until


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
    stop, thread, result = start_runtime(server, lambda _: ModuleResult("success"))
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
    stop, thread, _ = start_runtime(server, lambda _: ModuleResult("success"))
    try:
        assert wait_until(lambda: len(server.matching("/result")) == 3)
        assert len(server.matching("/result")) == 3
    finally:
        stop_runtime(stop, thread)


def test_shutdown_reports_cancel_and_returns(server: WorkerTestServer) -> None:
    module_started = threading.Event()

    def module(module_job: Any) -> None:
        module_started.set()
        module_job.stop.wait(2)
        raise JobStopped

    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []}) if not server.matching("/start") else (200, {"jobs": [], "cancel": []})
    stop, thread, result = start_runtime(server, module)
    assert module_started.wait(1)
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
        assert "max_parallel" not in payload
    finally:
        stop_runtime(stop, thread)
