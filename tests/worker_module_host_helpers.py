from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import signal
import sys
import time
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from marathon.modules._job import JobStopped, ModuleResult, RetryableError, SpawnedAsset
from marathon.worker.module_host import main
from marathon.worker.runtime import WorkerRuntime


def run_module(job: Any) -> Any:
    settings = job.settings
    mode = settings.get("test_mode", "result")
    marker = settings.get("marker")
    if marker:
        Path(marker).write_text("started", encoding="utf-8")
    marker_dir = settings.get("marker_dir")
    if marker_dir:
        marker_path = Path(marker_dir)
        marker_path.mkdir(exist_ok=True)
        (marker_path / Path(job.asset_path).name).write_text("started", encoding="utf-8")
    capture_path = settings.get("capture_metadata_file")
    if capture_path:
        Path(capture_path).write_text(json.dumps(dict(job.metadata)), encoding="utf-8")
    if mode in {"hang", "ignore_stop"}:
        if mode == "ignore_stop":
            time.sleep(float(settings.get("duration_s", 60)))
            return ModuleResult("done")
        while not job.stop.wait(0.02):
            pass
        raise JobStopped
    if mode in {"tree", "tree_ignore"}:
        child_code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)" if mode == "tree_ignore" else "import time; time.sleep(60)"
        child = subprocess.Popen([sys.executable, "-c", child_code])
        Path(settings["child_pid_file"]).write_text(str(child.pid), encoding="ascii")
        if mode == "tree_ignore":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            time.sleep(60)
        while not job.stop.wait(0.02):
            pass
        raise JobStopped
    if mode == "tool":
        return ModuleResult(str(job.tool(settings.get("tool_name", "test-tool"))))
    if mode == "barrier":
        marker_dir = Path(settings["marker_dir"])
        marker_dir.mkdir(exist_ok=True)
        (marker_dir / Path(job.asset_path).name).write_text("started", encoding="utf-8")
        expected = int(settings.get("expected", 2))
        while len(list(marker_dir.iterdir())) < expected and not job.stop.wait(0.02):
            pass
        if job.stop.is_set():
            raise JobStopped
    if mode == "exception" or (mode == "per_asset_exception" and job.asset_path == "/bad"):
        raise ValueError(settings.get("message", "kaputt"))
    if mode == "retry":
        raise RetryableError(settings.get("message", ""))
    if mode == "invalid":
        return None
    if mode == "progress":
        for item in settings["progress"]:
            job.report_progress(**item)
        return ModuleResult(settings.get("output", "done"), report=settings.get("report"))
    if mode == "sleep_return":
        time.sleep(float(settings.get("duration_s", 0.2)))
    if mode == "wait_file":
        release_file = Path(settings["release_file"])
        while not release_file.exists() and not job.stop.wait(0.02):
            pass
        if job.stop.is_set():
            raise JobStopped
    if mode == "raise_stop":
        raise JobStopped
    spawned = tuple(
        SpawnedAsset(item["path"], item["output"], tuple(item.get("log", [])), item.get("metadata"))
        for item in settings.get("spawned", [])
    )
    return ModuleResult(
        settings.get("output", job.asset_path),
        tuple(settings.get("log", [])),
        settings.get("asset_path"),
        spawned,
        metadata=settings.get("result_metadata"),
        report=settings.get("report"),
    )


def resolve_module(type_id: str) -> Any | None:
    if type_id == "missing":
        return None
    return SimpleNamespace(run=run_module)


def host_command() -> list[str]:
    return [sys.executable, str(Path(__file__).resolve())]


def start_runtime(
    server: Any,
    run_module: Any = None,
    *,
    settings: dict[str, Any] | None = None,
    host_command_factory: Any = host_command,
    **runtime_options: Any,
) -> tuple[Any, Any, list[int]]:
    import threading

    if settings is None and isinstance(run_module, dict):
        settings = run_module
    if settings is not None:
        poll_route = server.routes.get("poll")

        def poll_with_settings(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
            status, response = poll_route(payload) if poll_route is not None else (200, {"jobs": [], "cancel": []})
            response = dict(response)
            response["jobs"] = [
                {**offered, "settings": dict(settings)} if isinstance(offered, dict) else offered
                for offered in response.get("jobs", [])
            ]
            return status, response

        server.routes["poll"] = poll_with_settings
    limits = {
        name: runtime_options.pop(name, default)
        for name, default in (
            ("host_stop_grace_s", 0.15), ("host_kill_wait_s", 0.15),
            ("host_start_timeout_s", 1.0), ("host_exit_timeout_s", 0.2),
            ("progress_interval_s", 0.05),
        )
    }
    runtime = WorkerRuntime(
        server.url, "token", "w", "W", (), request_timeout_s=0.2,
        retry_delays_s=(0.05,), result_retry_s=0.05, result_deadline_s=0.6,
        shutdown_timeout_s=0.3, host_command=host_command_factory, **runtime_options,
    )
    for name, value in limits.items():
        setattr(runtime, name, value)
    stop = threading.Event()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(runtime.run(stop)), daemon=True)
    thread.start()
    return stop, thread, result


if __name__ == "__main__":
    raise SystemExit(main(resolve_module=resolve_module))
