from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from marathon.client.tools import ToolError
from marathon.modules._job import ModuleJob, ModuleResult, ToolMissing
from marathon.worker.__main__ import main
from marathon.worker import runtime as worker_runtime
from marathon.worker.runtime import WorkerRuntime
from worker_runtime_helpers import WorkerTestServer, server, job, stop_runtime, wait_until
from worker_module_host_helpers import host_command, start_runtime


def test_worker_capabilities_filters_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    class CatalogResult:
        stdout = '{"version":"test","capabilities":["worker"]}'

    monkeypatch.setattr(worker_runtime.subprocess, "run", lambda *args, **kwargs: CatalogResult())
    assert worker_runtime.worker_capabilities(lambda: ["python"]) == ["worker", "watchfolder"]


@pytest.mark.parametrize("catalog_json", ["[]", '{"capabilities":"worker"}', '{"capabilities":[1]}', '{"capabilities":["worker"]}', "not json"])
def test_worker_capabilities_invalid_catalog_falls_back(monkeypatch: pytest.MonkeyPatch, catalog_json: str) -> None:
    class CatalogResult:
        stdout = catalog_json

    monkeypatch.setattr(worker_runtime.subprocess, "run", lambda *args, **kwargs: CatalogResult())
    assert worker_runtime.worker_capabilities(lambda: ["python"]) == ["watchfolder"]


def test_worker_capabilities_timeout_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    def timed_out(*args: Any, **kwargs: Any) -> Any:
        raise worker_runtime.subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(worker_runtime.subprocess, "run", timed_out)
    assert worker_runtime.worker_capabilities(lambda: ["python"]) == ["watchfolder"]


def test_register_and_poll_report_availability_and_revision(server: WorkerTestServer) -> None:
    configs = []
    server.routes["register"] = lambda _: (200, {
        "status": "ready", "approved": True,
        "availability": {"config": {"blocked_processes": ["bad.exe"]}, "revision": 4},
    })
    polls = 0

    def poll(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal polls
        polls += 1
        assert payload["availability_revision"] == (4 if polls == 1 else 5)
        if polls == 1:
            return 200, {
                "jobs": [], "cancel": [], "status": "ready", "approved": True,
                "availability": {"config": {"blocked_processes": ["worse.exe"]}, "revision": 5},
            }
        return 200, {"jobs": [], "cancel": [], "status": "ready", "approved": True}

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, on_availability_config=lambda config, revision: configs.append((config, revision)))
    try:
        assert wait_until(lambda: len(server.matching("/poll")) >= 2)
        registration_payload = server.matching("/register")[0]["payload"]
        assert registration_payload == {
            "worker_id": "w", "name": "W", "client_version": worker_runtime.app_version,
            "capabilities": [], "protocol": 3, "platform": worker_runtime.platform_info.system(),
            "available": True, "availability_reason": "",
        }
        poll_payloads = [request["payload"] for request in server.matching("/poll")]
        assert poll_payloads[0] == {
            "worker_id": "w", "running": [], "available": True,
            "availability_reason": "", "availability_revision": 4,
        }
        assert poll_payloads[1]["availability_revision"] == 5
        assert configs == [
            ({"blocked_processes": ["bad.exe"]}, 4),
            ({"blocked_processes": ["worse.exe"]}, 5),
        ]
    finally:
        stop_runtime(stop, thread)


def test_poll_uses_minus_one_before_any_availability_revision(server: WorkerTestServer) -> None:
    seen = threading.Event()
    server.routes["poll"] = lambda payload: (seen.set() or 200, {"jobs": [], "cancel": []})
    stop, thread, _ = start_runtime(server)
    try:
        assert seen.wait(1)
        assert server.matching("/poll")[0]["payload"]["availability_revision"] == -1
    finally:
        stop_runtime(stop, thread)


def test_status_callbacks_cover_responses_and_server_failures(server: WorkerTestServer) -> None:
    statuses: list[dict[str, Any]] = []
    server.routes["register"] = lambda _: (200, {"status": "paused", "approved": False})
    polls = 0

    def poll(_: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        nonlocal polls
        polls += 1
        return (500, {}) if polls == 1 else (200, {"jobs": [], "cancel": [], "status": "ready", "approved": True})

    server.routes["poll"] = poll
    stop, thread, _ = start_runtime(server, on_status=statuses.append)
    try:
        assert wait_until(lambda: any(item["connected"] and item["status"] == "ready" for item in statuses))
        assert any(item["connected"] and item["status"] == "paused" and item["approved"] is False for item in statuses)
        assert any(item["connected"] is False for item in statuses)
        assert statuses[-1] == {
            "connected": True, "status": "ready", "approved": True,
            "available": True, "reason": "", "running": 0, "rejected": None,
        }
    finally:
        stop_runtime(stop, thread)


def test_status_callback_reports_connection_failure(server: WorkerTestServer) -> None:
    statuses: list[dict[str, Any]] = []
    runtime = WorkerRuntime(
        "http://127.0.0.1:1", "token", "w", "W", (), request_timeout_s=0.1,
        retry_delays_s=(0.01,), on_status=statuses.append,
    )
    stop = threading.Event()
    thread = threading.Thread(target=lambda: runtime.run(stop), daemon=True)
    thread.start()
    try:
        assert wait_until(lambda: any(item["connected"] is False for item in statuses), 1)
        assert statuses[0] == {
            "connected": False, "status": None, "approved": None,
            "available": True, "reason": "", "running": 0, "rejected": None,
        }
    finally:
        stop_runtime(stop, thread)


def test_unavailable_worker_does_not_start_offered_job(server: WorkerTestServer) -> None:
    calls = 0

    def availability() -> tuple[bool, str]:
        nonlocal calls
        calls += 1
        return (True, "") if calls == 1 else (False, "Wartung")

    server.routes["poll"] = lambda _: (200, {"jobs": [job()], "cancel": []})
    stop, thread, _ = start_runtime(server, availability=availability)
    try:
        assert wait_until(lambda: len(server.matching("/poll")) >= 1)
        assert not server.matching("/start")
        assert server.matching("/register")[0]["payload"]["available"] is True
        assert server.matching("/poll")[0]["payload"]["available"] is False
        assert server.matching("/poll")[0]["payload"]["availability_reason"] == "Wartung"
    finally:
        stop_runtime(stop, thread)


def test_availability_exception_marks_worker_unavailable(server: WorkerTestServer, caplog: pytest.LogCaptureFixture) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [], "cancel": []})

    def fail() -> tuple[bool, str]:
        raise RuntimeError("unavailable")

    stop, thread, _ = start_runtime(server, availability=fail)
    try:
        assert wait_until(lambda: bool(server.matching("/poll")))
        assert server.matching("/register")[0]["payload"]["available"] is False
        assert server.matching("/register")[0]["payload"]["availability_reason"] == "Verfügbarkeit nicht prüfbar"
        assert server.matching("/poll")[0]["payload"]["availability_reason"] == "Verfügbarkeit nicht prüfbar"
        assert "Verfügbarkeit" in caplog.text
    finally:
        stop_runtime(stop, thread)


def test_callback_exception_does_not_stop_runtime(server: WorkerTestServer) -> None:
    server.routes["poll"] = lambda _: (200, {"jobs": [], "cancel": []})

    def fail(_: dict[str, Any]) -> None:
        raise RuntimeError("callback failed")

    stop, thread, result = start_runtime(server, on_status=fail)
    try:
        assert wait_until(lambda: len(server.matching("/poll")) >= 1)
        assert thread.is_alive()
    finally:
        stop_runtime(stop, thread)
    assert result == [0]


def test_client_update_offer_is_forwarded(server: WorkerTestServer) -> None:
    offered: list[dict[str, Any]] = []
    server.routes["poll"] = lambda _: (200, {
        "jobs": [], "cancel": [], "client_update": {"version": "2.0", "url": "https://example.invalid/update"},
    })
    stop, thread, _ = start_runtime(server, on_update_offer=offered.append)
    try:
        assert wait_until(lambda: bool(offered))
        assert offered == [{"version": "2.0", "url": "https://example.invalid/update"}]
    finally:
        stop_runtime(stop, thread)


def test_module_job_tool_resolver_and_missing() -> None:
    tool = Path("/tools/ffmpeg")
    module_job = ModuleJob("/asset", {}, threading.Event(), lambda name: tool if name == "ffmpeg" else Path(name))
    assert module_job.tool("ffmpeg") == tool
    with pytest.raises(ToolMissing, match="Zusatzprogramm fehlt: ffmpeg"):
        ModuleJob("/asset", {}, threading.Event()).tool("ffmpeg")


def test_main_tools_dir_configures_tool_resolver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import marathon.worker.__main__ as worker_main

    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    captured: dict[str, Any] = {}

    class RuntimeStub:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured.update(kwargs)

        def run(self, stop: threading.Event) -> int:
            return 0

    monkeypatch.setenv("MARATHON_WORKER_TOKEN", "token")
    monkeypatch.setattr(worker_main, "WorkerRuntime", RuntimeStub)
    assert main([
        "--server", "https://localhost", "--worker-id", "w", "--name", "W", "--tools-dir", str(tools_dir),
    ]) == 0
    assert captured["tool_path"]("ffmpeg") == tools_dir / "ffmpeg"


def test_main_tools_dir_missing_raises_tool_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import marathon.worker.__main__ as worker_main

    captured: dict[str, Any] = {}

    class RuntimeStub:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured.update(kwargs)

        def run(self, stop: threading.Event) -> int:
            return 0

    monkeypatch.setenv("MARATHON_WORKER_TOKEN", "token")
    monkeypatch.setattr(worker_main, "WorkerRuntime", RuntimeStub)
    assert main([
        "--server", "https://localhost", "--worker-id", "w", "--name", "W", "--tools-dir", str(tmp_path / "absent"),
    ]) == 0
    with pytest.raises(ToolMissing, match="Zusatzprogramm fehlt: ffmpeg"):
        captured["tool_path"]("ffmpeg")


def test_runtime_passes_tool_resolver_to_module_host() -> None:
    tool = Path("/tools/ffmpeg")
    runtime = WorkerRuntime(
        "https://localhost", "token", "w", "W", (), host_command=host_command,
        tool_path=lambda name: tool if name == "ffmpeg" else Path(name),
    )
    payload = runtime._job_result("x", "/asset", {"test_mode": "tool", "tool_name": "ffmpeg"}, threading.Event())
    assert payload["output"] == str(tool)


def test_running_jobs_returns_current_job_count() -> None:
    runtime = WorkerRuntime("https://localhost", "token", "w", "W", ())
    assert runtime.running_jobs() == 0
    with runtime._jobs_lock:
        runtime._jobs["j1"] = worker_runtime._RunningJob("j1")
    assert runtime.running_jobs() == 1


@pytest.mark.parametrize("phase", ["register", "poll"])
def test_blocking_status_callback_does_not_block_stop(server: WorkerTestServer, phase: str) -> None:
    callback_started = threading.Event()
    release_callback = threading.Event()
    callback_threads: list[str] = []
    calls = 0

    def on_status(_: dict[str, Any]) -> None:
        nonlocal calls
        calls += 1
        should_block = calls == (1 if phase == "register" else 2)
        if should_block:
            callback_threads.append(threading.current_thread().name)
            callback_started.set()
            release_callback.wait()

    stop, thread, _ = start_runtime(server, on_status=on_status)
    try:
        assert callback_started.wait(1)
        stop.set()
        thread.join(1.8)
        stopped_promptly = not thread.is_alive()
    finally:
        release_callback.set()
        stop_runtime(stop, thread)
    assert stopped_promptly
    assert callback_threads == ["marathon-worker-callbacks"]


def test_availability_config_callbacks_keep_response_order(server: WorkerTestServer) -> None:
    callback_started = threading.Event()
    release_callback = threading.Event()
    revisions: list[int] = []

    def on_config(_: dict[str, Any], revision: int) -> None:
        if revision == 1:
            callback_started.set()
            release_callback.wait()
        revisions.append(revision)

    server.routes["register"] = lambda _: (200, {
        "status": "ready", "approved": True,
        "availability": {"config": {"blocked_processes": ["one.exe"]}, "revision": 1},
    })
    server.routes["poll"] = lambda _: (200, {
        "jobs": [], "cancel": [], "status": "ready", "approved": True,
        "availability": {"config": {"blocked_processes": ["two.exe"]}, "revision": 2},
    })
    stop, thread, _ = start_runtime(server, on_availability_config=on_config)
    try:
        assert callback_started.wait(1)
        assert wait_until(lambda: bool(server.matching("/poll")))
    finally:
        release_callback.set()
        stop_runtime(stop, thread)
    assert revisions == [1, 2]


def test_tool_store_error_is_returned_to_module_host() -> None:
    def missing_tool(_: str) -> Path:
        raise ToolError("Zusatzprogramm fehlt: ffmpeg")

    runtime = WorkerRuntime(
        "https://localhost", "token", "w", "W", (),
        host_command=host_command, tool_path=missing_tool,
    )
    payload = runtime._job_result(
        "x", "/asset", {"test_mode": "tool", "tool_name": "ffmpeg"}, threading.Event()
    )

    assert payload["outcome"] == "error"
    assert payload["error"] == "Zusatzprogramm fehlt: ffmpeg"
