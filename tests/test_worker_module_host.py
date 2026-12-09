from __future__ import annotations

import io
import json
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, ToolMissing
from marathon.worker import module_host


class QueueInput:
    def __init__(self, *lines: str) -> None:
        self.lines: queue.Queue[str | None] = queue.Queue()
        for line in lines:
            self.lines.put(line)

    def readline(self) -> str:
        line = self.lines.get(timeout=2)
        return "" if line is None else line

    def close(self) -> None:
        self.lines.put(None)


def invoke(job_data: dict[str, Any], run: Any, tail: str = "") -> tuple[int, list[dict[str, Any]]]:
    lines = [json.dumps(job_data) + "\n"]
    if tail:
        lines.extend(tail.splitlines(keepends=True))
    stdin = QueueInput(*lines)
    stdout = io.StringIO()
    code = module_host.main([], resolve_module=lambda _: SimpleNamespace(run=run), stdin=stdin, stdout=stdout)
    return code, [json.loads(line) for line in stdout.getvalue().splitlines()]


def test_module_result_includes_report_and_final_progress() -> None:
    def run(job: ModuleJob) -> ModuleResult:
        job.report_progress(0.2, rate=3.0, unit="fps")
        job.report_progress(1.4, rate=4.0, unit="fps", eta_s=0)
        return ModuleResult("done", report={"checks": ["ok"]})

    code, messages = invoke({"type_id": "test", "asset_path": "/x", "settings": {}, "metadata": {}}, run)

    assert code == 0
    assert messages[-1] == {"result": {
        "outcome": "result", "output": "done", "log": [], "asset_path": None, "spawned": [],
        "report": {"checks": ["ok"]}, "rate": 4.0, "rate_unit": "fps",
    }}
    assert messages[:-1] == [{"progress": {"done": 1.0, "rate": 4.0, "unit": "fps", "eta_s": 0}}]


def test_module_exception_result_rules() -> None:
    job_data = {"type_id": "test", "asset_path": "/x", "settings": {}, "metadata": {}}
    cases = [
        (lambda _: (_ for _ in ()).throw(JobStopped()), {"outcome": "cancelled"}),
        (lambda _: (_ for _ in ()).throw(RetryableError("again")), {"outcome": "error", "error": "again", "retry": True}),
        (lambda _: "invalid", {"outcome": "error", "error": "Modul lieferte kein ModuleResult"}),
    ]
    for run, expected in cases:
        code, messages = invoke(job_data, run)
        assert code == 0
        assert messages == [{"result": expected}]


def test_unknown_module_and_module_exception() -> None:
    stdin = io.StringIO(json.dumps({"type_id": "missing", "asset_path": "/x", "settings": {}, "metadata": {}}) + "\n")
    stdout = io.StringIO()
    assert module_host.main([], resolve_module=lambda _: None, stdin=stdin, stdout=stdout) == 0
    assert json.loads(stdout.getvalue()) == {"result": {"outcome": "error", "error": "Modultyp unbekannt: missing"}}

    code, messages = invoke(
        {"type_id": "test", "asset_path": "/x", "settings": {}, "metadata": {}},
        lambda _: (_ for _ in ()).throw(ValueError("kaputt")),
    )
    assert code == 0
    assert messages == [{"result": {"outcome": "error", "error": "kaputt"}}]


def test_tool_request_uses_bridge_reply_and_maps_tool_error() -> None:
    job_data = {"type_id": "test", "asset_path": "/x", "settings": {}, "metadata": {}}

    def run(job: ModuleJob) -> ModuleResult:
        return ModuleResult(str(job.tool("ffmpeg")))

    code, messages = invoke(job_data, run, json.dumps({"tool": "ffmpeg", "path": "/tools/ffmpeg"}) + "\n")
    assert code == 0
    assert messages == [
        {"tool": "ffmpeg"},
        {"result": {"outcome": "result", "output": "/tools/ffmpeg", "log": [], "asset_path": None, "spawned": []}},
    ]

    code, messages = invoke(job_data, run, json.dumps({"tool": "ffmpeg", "error": "missing"}) + "\n")
    assert code == 0
    assert messages == [{"tool": "ffmpeg"}, {"result": {"outcome": "error", "error": "missing"}}]


def test_stop_during_open_tool_request_does_not_wait_for_timeout() -> None:
    class QueueInput:
        def __init__(self) -> None:
            self.lines: queue.Queue[str | None] = queue.Queue()
            self.lines.put(json.dumps({"type_id": "test", "asset_path": "/x", "settings": {}, "metadata": {}}) + "\n")

        def readline(self) -> str:
            item = self.lines.get(timeout=2)
            return "" if item is None else item

        def close(self) -> None:
            self.lines.put(None)

    class SignalOutput(io.StringIO):
        def __init__(self) -> None:
            super().__init__()
            self.tool_requested = threading.Event()

        def flush(self) -> None:
            super().flush()
            if '"tool"' in self.getvalue():
                self.tool_requested.set()

    stdin = QueueInput()
    stdout = SignalOutput()
    result: list[int] = []
    worker = threading.Thread(target=lambda: result.append(module_host.main([], 
        resolve_module=lambda _: SimpleNamespace(run=lambda job: job.tool("ffmpeg")),
        stdin=stdin,
        stdout=stdout,
    )))
    worker.start()
    assert stdout.tool_requested.wait(1)
    started = time.monotonic()
    stdin.lines.put(json.dumps({"stop": True}) + "\n")
    worker.join(1)

    assert not worker.is_alive()
    assert time.monotonic() - started < 1
    assert result == [0]
    assert json.loads(stdout.getvalue().splitlines()[-1]) == {"result": {"outcome": "cancelled"}}


def test_catalog_lists_worker_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module_host, "app_version", "test-version")
    monkeypatch.setattr(module_host, "load_catalog", lambda: [{"id": "x", "execution": "worker"}, {"id": "web", "execution": "server"}])
    stdout = io.StringIO()
    assert module_host.main(["--catalog"], stdin=io.StringIO(), stdout=stdout) == 0
    assert json.loads(stdout.getvalue()) == {"version": "test-version", "capabilities": ["x"]}
