# IMPORTS
from collections.abc import Callable, Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass
import json
import logging
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any, TextIO

from marathon.common.version import app_version
from marathon.modules import catalog_module, load_catalog
from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, SpawnedAsset, ToolMissing


# CONFIG
logger = logging.getLogger("marathon.worker.module_host")
tool_response_timeout_s = 30.0
progress_interval_s = 1.0


# FUNC
@dataclass
class _ProgressReporter:
    stdout: TextIO
    interval_s: float = progress_interval_s
    write_lock: threading.Lock | None = None

    def __post_init__(self) -> None:
        self._condition = threading.Condition()
        self._pending: dict[str, Any] | None = None
        self._last_sent = time.monotonic()
        self._closing = False
        self._write_lock = self.write_lock or threading.Lock()
        self.last_progress: dict[str, Any] | None = None
        self._thread = threading.Thread(target=self._run, name="marathon-module-progress", daemon=True)
        self._thread.start()

    def report(self, done: float, rate: float | None = None, unit: str | None = None, eta_s: float | None = None) -> None:
        try:
            value = min(1.0, max(0.0, float(done)))
            progress = {"done": value, "rate": rate, "unit": unit, "eta_s": eta_s}
            with self._condition:
                if self._closing:
                    return
                self._pending = progress
                self._condition.notify()
        except Exception:
            return

    def _write(self, progress: Mapping[str, Any]) -> None:
        encoded = json.dumps({"progress": dict(progress)}, ensure_ascii=False)
        with self._write_lock:
            self.stdout.write(encoded + "\n")
            self.stdout.flush()
        self._last_sent = time.monotonic()
        self.last_progress = dict(progress)

    def _run(self) -> None:
        while True:
            with self._condition:
                while self._pending is None and not self._closing:
                    self._condition.wait()
                if self._pending is None and self._closing:
                    return
                delay = self.interval_s - (time.monotonic() - self._last_sent)
                if delay > 0 and not self._closing:
                    self._condition.wait(delay)
                    continue
                progress, self._pending = self._pending, None
                closing = self._closing
            if progress is not None:
                self._write(progress)
            if closing:
                return

    def close(self) -> None:
        with self._condition:
            self._closing = True
            self._condition.notify_all()
        self._thread.join()


class _InputReader:
    def __init__(self, stdin: TextIO, stop: threading.Event) -> None:
        self.messages: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.stop = stop
        self._stdin = stdin
        self._closed = False
        self.thread = threading.Thread(target=self._read, args=(stdin,), name="marathon-module-input", daemon=True)
        self.thread.start()

    def _read(self, stdin: TextIO) -> None:
        try:
            while True:
                line = stdin.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    self.messages.put({"_invalid": True})
                    continue
                if not isinstance(message, dict):
                    self.messages.put({"_invalid": True})
                    continue
                self.messages.put(message)
                if message.get("stop") is True:
                    self.stop.set()
                    return
        finally:
            self.messages.put(None)
            if not getattr(self, "_closed", False):
                self.stop.set()

    def close(self) -> None:
        self._closed = True
        if self._stdin is not sys.stdin:
            try:
                self._stdin.close()
            except (AttributeError, OSError, ValueError):
                pass
            self.thread.join(timeout=1.0)


def _result_payload(result: ModuleResult, last_progress: Mapping[str, Any] | None) -> dict[str, Any]:
    spawned = [
        {
            "path": asset.path,
            "output": asset.output,
            "log": list(asset.log),
            **({"metadata": dict(asset.metadata)} if asset.metadata is not None else {}),
        }
        for asset in result.spawned
    ]
    payload: dict[str, Any] = {
        "outcome": "result",
        "output": result.output,
        "log": list(result.log),
        "asset_path": result.asset_path,
        "spawned": spawned,
    }
    if result.metadata is not None:
        payload["metadata"] = dict(result.metadata)
    if result.report is not None:
        payload["report"] = dict(result.report)
    if last_progress is not None and last_progress.get("rate") is not None:
        payload["rate"] = last_progress["rate"]
        if last_progress.get("unit") is not None:
            payload["rate_unit"] = last_progress["unit"]
    return payload


def _catalog_result(stdout: TextIO, resolve_module: Callable[[str], Any | None]) -> int:
    del resolve_module
    try:
        capabilities = [
            spec["id"] for spec in load_catalog()
            if spec.get("execution") == "worker"
        ]
        stdout.write(json.dumps({"version": app_version, "capabilities": capabilities}, ensure_ascii=False) + "\n")
        stdout.flush()
        return 0
    except Exception:
        logger.exception("Katalog konnte nicht gelesen werden")
        return 1


def main(
    argv: list[str] | None = None,
    resolve_module: Callable[[str], Any | None] = catalog_module,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> int:
    """Run one catalog query or one module job using the line-based host protocol."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments == ["--catalog"]:
        return _catalog_result(stdout, resolve_module)
    if arguments:
        logger.error("Unbekannte Modul-Host-Optionen: %s", " ".join(arguments))
        return 2

    first_line = stdin.readline()
    try:
        request = json.loads(first_line)
        if not isinstance(request, dict):
            raise ValueError("Job-Eingabe muss ein JSON-Objekt sein")
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        logger.error("Ungültige Job-Eingabe für Modul-Host")
        return 2

    stop = threading.Event()
    reader = _InputReader(stdin, stop)
    output_lock = threading.Lock()
    reporter = _ProgressReporter(stdout, interval_s=progress_interval_s, write_lock=output_lock)
    last_progress: dict[str, Any] | None = None

    def write_message(message: Mapping[str, Any]) -> None:
        encoded = json.dumps(message, ensure_ascii=False)
        with output_lock:
            stdout.write(encoded + "\n")
            stdout.flush()

    def tool_path(name: str) -> Path:
        write_message({"tool": name})
        deadline = time.monotonic() + tool_response_timeout_s
        while True:
            if stop.is_set():
                raise JobStopped
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ToolMissing(f"Zusatzprogramm fehlt: {name}")
            try:
                response = reader.messages.get(timeout=min(0.05, remaining))
            except queue.Empty:
                continue
            if response is None:
                raise JobStopped
            if response.get("stop") is True:
                raise JobStopped
            if response.get("tool") != name:
                continue
            error = response.get("error")
            if isinstance(error, str) and error:
                raise ToolMissing(error)
            path = response.get("path")
            if isinstance(path, str) and path:
                return Path(path)
            raise ToolMissing(f"Zusatzprogramm fehlt: {name}")

    try:
        type_id = str(request.get("type_id", ""))
        try:
            module = resolve_module(type_id)
            if module is None:
                result_payload = {"outcome": "error", "error": f"Modultyp unbekannt: {type_id}"}
            else:
                job = ModuleJob(
                    str(request.get("asset_path", "")),
                    request.get("settings") if isinstance(request.get("settings"), Mapping) else {},
                    stop,
                    tool_path,
                    request.get("metadata") if isinstance(request.get("metadata"), Mapping) else {},
                    reporter.report,
                )
                try:
                    with redirect_stdout(sys.stderr):
                        result = module.run(job)
                except JobStopped:
                    result_payload = {"outcome": "cancelled"}
                except RetryableError as error:
                    result_payload = {"outcome": "error", "error": str(error) or "RetryableError", "retry": True}
                except Exception as error:
                    result_payload = {"outcome": "error", "error": str(error) or type(error).__name__}
                else:
                    if not isinstance(result, ModuleResult):
                        result_payload = {"outcome": "error", "error": "Modul lieferte kein ModuleResult"}
                    else:
                        with reporter._condition:
                            last_progress = reporter._pending
                        result_payload = _result_payload(result, last_progress)
        except JobStopped:
            result_payload = {"outcome": "cancelled"}
        except RetryableError as error:
            result_payload = {"outcome": "error", "error": str(error) or "RetryableError", "retry": True}
        except Exception as error:
            result_payload = {"outcome": "error", "error": str(error) or type(error).__name__}
    finally:
        reader.close()
        reporter.close()
        last_progress = reporter.last_progress or last_progress
        if result_payload.get("outcome") == "result" and reporter.last_progress is not None:
            result_payload.update(_result_payload(result, reporter.last_progress))
    write_message({"result": result_payload})
    return 0


# EXEC
if __name__ == "__main__":
    raise SystemExit(main())
