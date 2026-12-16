# IMPORTS
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
import http.client
import json
import logging
import os
import platform as platform_info
import queue
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from marathon.common.folder_scan import FileStat, FolderUnavailable, ScanStopped, WatchSettings, iter_folder
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed, ensure_login
from marathon.common.share_mount import ensure_mount
from marathon.common.version import app_version
from marathon.worker import fs_listing


# CONFIG
api_prefix = "/api/v1"
logger = logging.getLogger("marathon.worker")
fs_listing_slot_timeout_s = 15.0
scan_slots = 2
scan_page_timeout_s = 30
scan_retry_delays_s = (1, 2, 5, 10)
scan_default_page_files = 5000
scan_default_heartbeat_s = 20
host_stop_grace_s = 10.0
host_kill_wait_s = 5.0
host_start_timeout_s = 30.0
host_exit_timeout_s = 5.0
catalog_timeout_s = 30.0
progress_interval_s = 1.0
host_poll_interval_s = 0.05
taskkill_timeout_s = 5.0


# FUNC
















def _unused_module_resolver(_module_id: str) -> None:
    """Keep the legacy resolver callback inert; modules execute in the host."""
    return None


def _use_mounts() -> bool:
    return sys.platform == "linux"


def _ensure_share_logins(credentials: object, stop: threading.Event) -> None:
    """Authenticate file servers without passing credentials to module hosts."""
    if not isinstance(credentials, list):
        return
    use_mounts = _use_mounts()
    for credential in credentials:
        if stop.is_set():
            return
        if not isinstance(credential, Mapping):
            continue
        server = credential.get("server")
        username = credential.get("username")
        password = credential.get("password")
        if not all(isinstance(value, str) for value in (server, username, password)):
            continue
        if not use_mounts:
            ensure_login(server, username, password, stop=stop)
            continue
        shares = credential.get("shares")
        if not (server and username and password) or not isinstance(shares, list):
            continue
        for share in shares:
            if stop.is_set():
                return
            if isinstance(share, str) and share:
                ensure_mount(server, share, username, password, stop=stop)


@dataclass
class _RunningJob:
    job_id: str
    stop: threading.Event = field(default_factory=threading.Event)
    threads: list[threading.Thread] = field(default_factory=list)
    remaining_assets: int = 0
    progress_by_asset: dict[str, dict[str, Any]] = field(default_factory=dict)
    progress_condition: threading.Condition = field(default_factory=threading.Condition)
    progress_pending: dict[str, Any] | None = None
    progress_thread: threading.Thread | None = None
    progress_stopping: bool = False


def _default_host_command() -> list[str]:
    return [sys.executable, "-m", "marathon.worker.module_host"]


def _terminate_process_tree(process: Any, *, force: bool) -> None:
    if os.name == "nt":
        command = ["taskkill", "/PID", str(process.pid), "/T"]
        if force:
            command.append("/F")
        try:
            completed = subprocess.run(
                command, capture_output=True, timeout=taskkill_timeout_s, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is None or completed.returncode != 0:
            try:
                process.kill()
            except OSError:
                pass
        return
    try:
        os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
    except ProcessLookupError:
        pass


def worker_capabilities(host_command: Callable[[], list[str]] = _default_host_command) -> list[str]:
    """Return worker-host catalog IDs, falling back to watchfolder if unavailable."""
    try:
        completed = subprocess.run(
            [*host_command(), "--catalog"], capture_output=True, text=True, encoding="utf-8",
            timeout=catalog_timeout_s, check=True,
        )
        response = json.loads(completed.stdout)
        if not isinstance(response, Mapping):
            raise ValueError("Ungültige Katalog-Antwort")
        version = response.get("version")
        if not isinstance(version, str) or not version.strip():
            raise ValueError("Ungültige Katalog-Antwort")
        capabilities = response.get("capabilities")
        if not isinstance(capabilities, list) or any(not isinstance(value, str) for value in capabilities):
            raise ValueError("Ungültige Katalog-Antwort")
        return [*dict.fromkeys([*capabilities, "watchfolder"])]
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as error:
        logger.warning("Laufzeit fehlt oder Katalog nicht lesbar: %s", error)
        return ["watchfolder"]


class WorkerRuntime:
    """Register with a Marathon server, execute offered jobs, and report results.

    `resolve_module` is retained for compatibility but is unused; module execution
    happens in a separate host process. Callbacks run in the worker control thread.
    """

    def __init__(
        self,
        server_url: str,
        token: str,
        worker_id: str,
        name: str,
        capabilities: Sequence[str],
        resolve_module: Callable[[str], Any | None] = _unused_module_resolver,
        request_timeout_s: float = 10.0,
        retry_delays_s: Sequence[float] = (1, 2, 5, 10),
        result_retry_s: float = 2.0,
        result_deadline_s: float = 120.0,
        shutdown_timeout_s: float = 10.0,
        ssl_context: ssl.SSLContext | None = None,
        availability: Callable[[], tuple[bool, str]] | None = None,
        on_status: Callable[[dict[str, Any]], None] | None = None,
        on_availability_config: Callable[[dict[str, Any], int], None] | None = None,
        on_update_offer: Callable[[Mapping[str, Any]], None] | None = None,
        tool_path: Callable[[str], Path] | None = None,
        host_command: Callable[[], list[str]] = _default_host_command,
    ) -> None:
        if request_timeout_s <= 0 or result_retry_s < 0 or result_deadline_s < 0 or shutdown_timeout_s < 0:
            raise ValueError("Zeitlimits müssen gültig und nicht negativ sein")
        if any(delay < 0 for delay in retry_delays_s):
            raise ValueError("retry_delays_s darf keine negativen Werte enthalten")
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.worker_id = worker_id
        self.name = name
        self.capabilities = list(capabilities)
        self.resolve_module = resolve_module
        self.request_timeout_s = request_timeout_s
        self.retry_delays_s = tuple(retry_delays_s)
        self.result_retry_s = result_retry_s
        self.result_deadline_s = result_deadline_s
        self.shutdown_timeout_s = shutdown_timeout_s
        self.ssl_context = ssl_context
        self.availability = availability
        self.on_status = on_status
        self.on_availability_config = on_availability_config
        self.on_update_offer = on_update_offer
        self.tool_path = tool_path
        self.host_command = host_command
        self.host_stop_grace_s = host_stop_grace_s
        self.host_kill_wait_s = host_kill_wait_s
        self.host_start_timeout_s = host_start_timeout_s
        self.host_exit_timeout_s = host_exit_timeout_s
        self.progress_interval_s = progress_interval_s
        self._availability_revision = -1
        self._available = True
        self._availability_reason = ""
        self._last_status: str | None = None
        self._last_approved: bool | None = None
        self._last_poll_status: str | None = None
        self._last_poll_approved: bool | None = None
        self._last_connected = False
        self._callback_condition = threading.Condition()
        self._callback_queue: deque[tuple[str, Any] | None] = deque()
        self._callback_thread: threading.Thread | None = None
        self._callback_stopping = False
        self._callback_active: str | None = None
        self._jobs: dict[str, _RunningJob] = {}
        self._jobs_lock = threading.Lock()
        self._stop = threading.Event()
        self._fs_listing_semaphore = threading.BoundedSemaphore(4)
        self._scan_semaphore = threading.BoundedSemaphore(scan_slots)
        self._scan_request_ids: set[str] = set()
        self._scan_request_ids_lock = threading.Lock()

    def _post(self, path: str, payload: Mapping[str, Any], timeout_s: float) -> tuple[int | None, dict[str, Any]]:
        request = Request(
            f"{self.server_url}{api_prefix}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout_s, context=self.ssl_context) as response:
                status = response.status
                body = response.read()
        except HTTPError as error:
            status = error.code
            body = error.read()
        except (URLError, http.client.HTTPException, TimeoutError, OSError, ValueError):
            return None, {}
        try:
            decoded = json.loads(body) if body else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            decoded = {}
        return status, decoded if isinstance(decoded, dict) else {}

    def _post_interruptible(
        self,
        path: str,
        payload: Mapping[str, Any],
        timeout_s: float,
        stop: threading.Event,
    ) -> tuple[int | None, dict[str, Any]]:
        completed = threading.Event()
        result: list[tuple[int | None, dict[str, Any]]] = []

        def request() -> None:
            try:
                result.append(self._post(path, payload, timeout_s))
            finally:
                completed.set()

        threading.Thread(target=request, name="marathon-worker-request", daemon=True).start()
        while not completed.wait(0.05):
            if stop.is_set():
                return None, {}
        return result[0] if result else (None, {})

    def _retry_delay(self, attempt: int) -> float:
        if not self.retry_delays_s:
            return 1.0
        return self.retry_delays_s[min(attempt, len(self.retry_delays_s) - 1)]

    def _register(self, stop: threading.Event) -> tuple[int | None, dict[str, Any]]:
        attempt = 0
        while not stop.is_set():
            availability = self._evaluate_availability(stop)
            if availability is None:
                break
            available, reason = availability
            payload = {
                "worker_id": self.worker_id,
                "name": self.name,
                "client_version": app_version,
                "capabilities": self.capabilities,
                "protocol": 3,
                "platform": platform_info.system(),
                "available": available,
                "availability_reason": reason,
            }
            status, response = self._post_interruptible("/worker/register", payload, self.request_timeout_s, stop)
            if stop.is_set():
                break
            self._notify_response(status, response)
            if status is not None and 200 <= status < 300:
                return status, response
            if status == 401:
                return status, response
            logger.warning("Worker-Anmeldung fehlgeschlagen; neuer Versuch")
            if stop.wait(self._retry_delay(attempt)):
                break
            attempt += 1
        return None, {}

    def _running_ids(self) -> list[str]:
        with self._jobs_lock:
            return list(self._jobs)

    def running_jobs(self) -> int:
        """Return the number of currently running jobs."""
        with self._jobs_lock:
            return len(self._jobs)

    def _evaluate_availability(self, stop: threading.Event) -> tuple[bool, str] | None:
        if stop.is_set():
            return None
        try:
            available, reason = self.availability() if self.availability is not None else (True, "")
            result = bool(available), str(reason)
        except Exception:
            logger.warning("Verfügbarkeit nicht prüfbar", exc_info=True)
            result = False, "Verfügbarkeit nicht prüfbar"
        if stop.is_set():
            return None
        self._available, self._availability_reason = result
        return result

    def _start_callback_thread(self) -> None:
        if all(callback is None for callback in (self.on_status, self.on_availability_config, self.on_update_offer)):
            return
        self._callback_thread = threading.Thread(
            target=self._callback_loop, name="marathon-worker-callbacks", daemon=True
        )
        self._callback_thread.start()

    def _enqueue_callback(self, kind: str, value: Any, *, preserve_status: bool = False) -> None:
        with self._callback_condition:
            if self._callback_stopping or (kind == "status" and self._stop.is_set()):
                return
            if kind == "status" and preserve_status:
                preserved = [
                    index
                    for index, item in enumerate(self._callback_queue)
                    if item is not None and item[0] == "preserved_status"
                ]
                if len(preserved) >= 2:
                    oldest = preserved[0]
                    self._callback_queue = deque(
                        item for index, item in enumerate(self._callback_queue) if index != oldest
                    )
                kind = "preserved_status"
            elif kind == "status":
                self._callback_queue = deque(
                    item for item in self._callback_queue if item is None or item[0] != "status"
                )
            self._callback_queue.append((kind, value))
            self._callback_condition.notify()

    def _callback_loop(self) -> None:
        callbacks = {
            "status": self.on_status,
            "availability": self.on_availability_config,
            "update": self.on_update_offer,
        }
        while True:
            with self._callback_condition:
                while not self._callback_queue:
                    self._callback_condition.wait()
                item = self._callback_queue.popleft()
                self._callback_condition.notify_all()
            if item is None:
                return
            kind, value = item
            callback_kind = "status" if kind == "preserved_status" else kind
            if callback_kind == "status" and self._stop.is_set():
                continue
            callback = callbacks[callback_kind]
            if callback is None:
                continue
            with self._callback_condition:
                self._callback_active = callback_kind
            try:
                if callback_kind == "availability":
                    callback(value[0], value[1])
                else:
                    callback(value)
            except Exception:
                logger.exception("Fehler im Worker-Callback (%s)", callback_kind)
            finally:
                with self._callback_condition:
                    self._callback_active = None
                    self._callback_condition.notify_all()

    def _stop_callback_thread(self) -> None:
        if self._callback_thread is None:
            return
        with self._callback_condition:
            self._callback_stopping = True
            self._callback_queue.append(None)
            self._callback_condition.notify()
            if self._callback_active != "status":
                self._callback_condition.wait_for(
                    lambda: self._callback_active in (None, "status")
                    and not any(
                        item is not None and item[0] not in ("status", "preserved_status")
                        for item in self._callback_queue
                    ),
                    timeout=1.0,
                )

    def _notify_status(self, *, rejected: str | None = None, preserve: bool = False) -> None:
        if self.on_status is None:
            return
        self._enqueue_callback("status", {
            "connected": self._last_connected,
            "status": self._last_status,
            "approved": self._last_approved,
            "available": self._available,
            "reason": self._availability_reason,
            "running": self.running_jobs(),
            "rejected": rejected,
        }, preserve_status=preserve)

    def _notify_response(self, status: int | None, response: Mapping[str, Any], *, is_poll: bool = False) -> None:
        connected = status is not None and status < 500
        self._last_connected = connected
        successful = status is not None and 200 <= status < 300
        if successful:
            if isinstance(response.get("status"), str):
                self._last_status = response["status"]
            if isinstance(response.get("approved"), bool):
                self._last_approved = response["approved"]
            if is_poll:
                if isinstance(response.get("status"), str):
                    self._last_poll_status = response["status"]
                if isinstance(response.get("approved"), bool):
                    self._last_poll_approved = response["approved"]
            availability = response.get("availability")
            if isinstance(availability, Mapping):
                config = availability.get("config")
                revision = availability.get("revision")
                if isinstance(config, Mapping) and type(revision) is int:
                    self._availability_revision = revision
                    if self.on_availability_config is not None:
                        self._enqueue_callback("availability", (dict(config), revision))
            update = response.get("client_update")
            if is_poll and isinstance(update, Mapping) and self.on_update_offer is not None:
                self._enqueue_callback("update", dict(update))
        detail = response.get("detail")
        rejected = detail if status == 403 and isinstance(detail, str) and detail else None
        self._notify_status(rejected=rejected)

    def _poll(self, timeout_s: float, stop: threading.Event) -> tuple[int | None, dict[str, Any]]:
        completed = threading.Event()
        result: list[tuple[int | None, dict[str, Any]]] = []
        def request_loop() -> None:
            attempt = 0
            try:
                while not stop.is_set():
                    availability = self._evaluate_availability(stop)
                    if availability is None:
                        return
                    available, reason = availability
                    payload = {
                        "worker_id": self.worker_id,
                        "running": self._running_ids(),
                        "available": available,
                        "availability_reason": reason,
                        "availability_revision": self._availability_revision,
                    }
                    if self._last_poll_status is not None:
                        payload["known_status"] = self._last_poll_status
                    if self._last_poll_approved is not None:
                        payload["known_approved"] = self._last_poll_approved
                    status, response = self._post("/worker/poll", payload, timeout_s)
                    if stop.is_set():
                        return
                    self._notify_response(status, response, is_poll=True)
                    if status == 401 or (status == 404 and response.get("detail") == "Worker unbekannt"):
                        result.append((status, response))
                        return
                    if status is not None and 200 <= status < 300:
                        result.append((status, response))
                        return
                    if stop.wait(self._retry_delay(attempt)):
                        return
                    attempt += 1
            finally:
                completed.set()

        threading.Thread(target=request_loop, name="marathon-worker-poll", daemon=True).start()
        while not completed.wait(0.05):
            if stop.is_set():
                return None, {}
        return result[0] if result else (None, {})

    def _start_job(self, offered: Mapping[str, Any], stop: threading.Event) -> tuple[int | None, bool]:
        job_id = str(offered.get("job_id", ""))
        if not job_id:
            return None, False
        offered_assets = offered.get("assets")
        if not isinstance(offered_assets, list):
            return None, False
        assets = [
            asset for asset in offered_assets
            if isinstance(asset, Mapping) and asset.get("id") not in (None, "")
        ]
        if not assets:
            return None, False
        with self._jobs_lock:
            if job_id in self._jobs or self._jobs:
                return None, False
        status, _ = self._post_interruptible(
            f"/worker/jobs/{job_id}/start", {"worker_id": self.worker_id}, self.request_timeout_s, stop
        )
        if status != 200:
            return (3 if status == 401 else None), False
        state = _RunningJob(job_id, remaining_assets=len(assets))
        with self._jobs_lock:
            if self._jobs:
                return None, False
            self._jobs[job_id] = state
        self._notify_status(preserve=True)
        type_id = str(offered.get("type_id", ""))
        settings = offered.get("settings") or {}
        credentials = offered.get("credentials", [])
        state.threads = [
            threading.Thread(
                target=self._run_asset,
                args=(
                    state,
                    type_id,
                    str(asset["id"]),
                    str(asset.get("path", "")),
                    settings,
                    asset.get("metadata") or {},
                    credentials,
                ),
                name=f"marathon-asset-{job_id}-{asset['id']}",
                daemon=True,
            )
            for asset in assets
        ]
        for thread in state.threads:
            thread.start()
        return None, True

    def _job_result(
        self,
        type_id: str,
        asset_path: str,
        settings: Mapping[str, Any],
        stop: threading.Event,
        metadata: Mapping[str, Any] | None = None,
        state: _RunningJob | None = None,
        asset_id: str = "",
    ) -> dict[str, Any]:
        base = {"worker_id": self.worker_id}
        command: list[str] = []
        process: subprocess.Popen[bytes] | None = None
        reader: threading.Thread | None = None
        messages: queue.Queue[tuple[str, Any]] = queue.Queue()
        stderr_file = tempfile.TemporaryFile()
        result_payload: dict[str, Any] | None = None
        invalid_reason: str | None = None
        stop_sent = False
        stop_deadline: float | None = None
        kill_deadline: float | None = None
        result_deadline: float | None = None
        startup_expired = False
        startup_kill_deadline: float | None = None
        force_sent = False
        tool_request_id = 0

        def read_stdout(pipe: Any) -> None:
            try:
                for raw_line in iter(pipe.readline, b""):
                    try:
                        message = json.loads(raw_line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        messages.put(("invalid", raw_line.decode("utf-8", errors="replace").strip()))
                        continue
                    if not isinstance(message, dict):
                        messages.put(("invalid", str(message)))
                    elif "progress" in message:
                        messages.put(("progress", message["progress"]))
                    elif "tool" in message:
                        messages.put(("tool", message))
                    elif (
                        "result" in message
                        and isinstance(message["result"], dict)
                        and message["result"].get("outcome") in ("result", "error", "cancelled")
                    ):
                        messages.put(("result", message["result"]))
                    else:
                        messages.put(("invalid", raw_line.decode("utf-8", errors="replace").strip()))
            except (OSError, ValueError) as error:
                messages.put(("reader_error", str(error)))
            finally:
                messages.put(("eof", None))

        def send_host_message(message: Mapping[str, Any]) -> bool:
            if process is None or process.stdin is None:
                return False
            try:
                process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
                process.stdin.flush()
                return True
            except (BrokenPipeError, OSError, ValueError):
                return False

        def stop_tree(*, force: bool) -> None:
            if process is not None and (process.poll() is None or (force and os.name != "nt")):
                _terminate_process_tree(process, force=force)

        def stderr_summary() -> str:
            try:
                stderr_file.flush()
                stderr_file.seek(0, os.SEEK_END)
                size = stderr_file.tell()
                stderr_file.seek(max(0, size - 8192))
                lines = stderr_file.read().decode("utf-8", errors="replace").splitlines()
                return lines[-1].strip() if lines and lines[-1].strip() else str(process.returncode if process else "unknown")
            except (OSError, ValueError):
                return str(process.returncode if process else "unknown")

        try:
            try:
                command = self.host_command()
                if not command:
                    raise OSError("Host-Befehl ist leer")
                creation_options: dict[str, Any] = {}
                if os.name == "nt":
                    creation_options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                else:
                    creation_options["start_new_session"] = True
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=stderr_file,
                    bufsize=0,
                    **creation_options,
                )
            except (OSError, ValueError) as error:
                return {**base, "outcome": "error", "error": f"Laufzeit nicht verfügbar: {error}", "retry": True}

            reader = threading.Thread(
                target=read_stdout, args=(process.stdout,), name=f"marathon-host-reader-{asset_id}", daemon=True
            )
            reader.start()
            start_deadline = time.monotonic() + self.host_start_timeout_s
            job_line = {
                "type_id": type_id,
                "asset_path": asset_path,
                "settings": dict(settings),
                "metadata": dict(metadata or {}),
            }
            if not send_host_message(job_line):
                invalid_reason = "Eingabe konnte nicht gesendet werden"

            while True:
                now = time.monotonic()
                if stop.is_set() and not stop_sent:
                    send_host_message({"stop": True})
                    stop_sent = True
                    stop_deadline = now + self.host_stop_grace_s
                if stop_deadline is not None and now >= stop_deadline and process.poll() is None:
                    stop_tree(force=False)
                    stop_deadline = None
                    kill_deadline = now + self.host_kill_wait_s
                    force_sent = False
                if kill_deadline is not None and now >= kill_deadline and process.poll() is None:
                    if force_sent:
                        break
                    stop_tree(force=True)
                    force_sent = True
                    kill_deadline = now + max(host_poll_interval_s, self.host_kill_wait_s)
                if result_payload is not None and process.poll() is None:
                    if result_deadline is None:
                        result_deadline = now + self.host_exit_timeout_s
                    elif now >= result_deadline:
                        stop_tree(force=False)
                        result_deadline = now + self.host_kill_wait_s
                        kill_deadline = result_deadline
                        force_sent = False
                if now >= start_deadline and result_payload is None and process.poll() is None and not startup_expired:
                    invalid_reason = invalid_reason or "Zeitüberschreitung beim Modul-Host-Start"
                    startup_expired = True
                    startup_kill_deadline = now + self.host_kill_wait_s
                    stop_tree(force=True)
                if startup_expired and startup_kill_deadline is not None and now >= startup_kill_deadline:
                    break
                if process.poll() is not None and (result_payload is not None or stop.is_set() or startup_expired):
                    break
                try:
                    kind, value = messages.get(timeout=host_poll_interval_s)
                except queue.Empty:
                    if process.poll() is not None:
                        break
                    continue
                if kind == "progress":
                    if isinstance(value, Mapping) and state is not None:
                        self._queue_progress(state, asset_id, value)
                elif kind == "tool":
                    name = value.get("tool")
                    if not isinstance(name, str) or not name:
                        invalid_reason = "Ungültige Zusatzprogramm-Anfrage"
                        continue
                    tool_request_id += 1
                    request_id = tool_request_id

                    def resolve_tool_request(name: str = name, request_id: int = request_id) -> None:
                        try:
                            if self.tool_path is None:
                                raise ToolMissing(f"Zusatzprogramm fehlt: {name}")
                            path = Path(self.tool_path(name)).resolve()
                            response = {"tool": name, "path": str(path)}
                        except Exception as error:
                            response = {
                                "tool": name,
                                "error": str(error) or f"Zusatzprogramm fehlt: {name}",
                            }
                        messages.put(("tool_result", (request_id, response)))

                    threading.Thread(
                        target=resolve_tool_request,
                        name=f"marathon-tool-resolver-{asset_id}-{request_id}",
                        daemon=True,
                    ).start()
                elif kind == "tool_result":
                    request_id, response = value
                    if request_id != tool_request_id or stop.is_set() or process.poll() is not None or result_payload is not None:
                        continue
                    send_host_message(response)
                elif kind == "result":
                    result_payload = dict(value)
                elif kind == "invalid":
                    invalid_reason = invalid_reason or f"Ungültige Ergebniszeile: {value}"
                elif kind == "reader_error":
                    invalid_reason = invalid_reason or str(value)
                elif kind == "eof" and process.poll() is not None:
                    break

            if stop.is_set():
                return {**base, "outcome": "cancelled"}
            if process.poll() is None:
                try:
                    process.wait(timeout=self.host_exit_timeout_s)
                except subprocess.TimeoutExpired:
                    stop_tree(force=False)
                    try:
                        process.wait(timeout=self.host_kill_wait_s)
                    except subprocess.TimeoutExpired:
                        stop_tree(force=True)
                        process.wait(timeout=max(1.0, self.host_kill_wait_s))
            if invalid_reason is not None or result_payload is None:
                return {
                    **base,
                    "outcome": "error",
                    "error": f"Modul-Host beendet ohne Ergebnis: {stderr_summary()}",
                    "retry": True,
                }
            return {**base, **result_payload}
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            if stop.is_set():
                return {**base, "outcome": "cancelled"}
            return {**base, "outcome": "error", "error": f"Modul-Host beendet ohne Ergebnis: {error}", "retry": True}
        finally:
            if process is not None:
                if process.poll() is None:
                    if stop.is_set():
                        send_host_message({"stop": True})
                    stop_tree(force=True)
                    try:
                        process.wait(timeout=max(1.0, self.host_kill_wait_s))
                    except subprocess.TimeoutExpired:
                        pass
                elif os.name != "nt":
                    stop_tree(force=True)
                for pipe in (process.stdin, process.stdout):
                    if pipe is not None:
                        pipe.close()
            if reader is not None:
                reader.join(timeout=1.0)
            stderr_file.close()

    def _queue_progress(self, state: _RunningJob, asset_id: str, value: Mapping[str, Any]) -> None:
        done = value.get("done")
        if isinstance(done, (int, float)):
            with state.progress_condition:
                state.progress_by_asset[asset_id] = dict(value)
                reports = list(state.progress_by_asset.values())
                rates = [item["rate"] for item in reports if isinstance(item.get("rate"), (int, float))]
                etas = [item["eta_s"] for item in reports if isinstance(item.get("eta_s"), (int, float))]
                units = [item["unit"] for item in reports if isinstance(item.get("unit"), str)]
                state.progress_pending = {
                    "worker_id": self.worker_id,
                    "done": sum(float(item["done"]) for item in reports) / len(reports),
                    "rate": sum(float(rate) for rate in rates) if rates else None,
                    "unit": units[0] if units else None,
                    "eta_s": max(etas) if etas else None,
                }
                if state.progress_thread is None:
                    state.progress_thread = threading.Thread(
                        target=self._progress_loop, args=(state,), name=f"marathon-progress-{state.job_id}", daemon=True
                    )
                    state.progress_thread.start()
                state.progress_condition.notify()

    def _progress_loop(self, state: _RunningJob) -> None:
        last_sent = 0.0
        while True:
            with state.progress_condition:
                while state.progress_pending is None and not state.progress_stopping:
                    state.progress_condition.wait()
                if state.progress_stopping:
                    return
                delay = self.progress_interval_s - (time.monotonic() - last_sent)
                if delay > 0:
                    state.progress_condition.wait(delay)
                    continue
                payload, state.progress_pending = state.progress_pending, None
            if payload is None:
                continue
            status, _ = self._post(f"/worker/jobs/{state.job_id}/progress", payload, self.request_timeout_s)
            if status is None or not 200 <= status < 300:
                logger.warning("Fortschritt für Job %s konnte nicht gesendet werden (HTTP %s)", state.job_id, status)
            last_sent = time.monotonic()

    def _stop_progress(self, state: _RunningJob) -> None:
        with state.progress_condition:
            state.progress_stopping = True
            state.progress_pending = None
            state.progress_condition.notify_all()

    def _send_result(self, state: _RunningJob, asset_id: str, payload: Mapping[str, Any]) -> None:
        deadline = time.monotonic() + self.result_deadline_s
        shutdown_attempted = False
        while True:
            shutting_down = self._stop.is_set()
            if shutting_down and shutdown_attempted:
                return
            if shutting_down:
                shutdown_attempted = True
            status, _ = self._post(
                f"/worker/jobs/{state.job_id}/assets/{asset_id}/result", payload, self.request_timeout_s
            )
            if status is not None and 200 <= status < 300 or status in (403, 404):
                return
            if self._stop.is_set():
                continue
            if status is None or status >= 500:
                self._stop.wait(self.result_retry_s)
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if self._stop.wait(min(self.result_retry_s, remaining)):
                continue

    def _run_asset(
        self,
        state: _RunningJob,
        type_id: str,
        asset_id: str,
        asset_path: str,
        settings: Mapping[str, Any],
        metadata: Mapping[str, Any],
        credentials: object = None,
    ) -> None:
        try:
            try:
                _ensure_share_logins(credentials, state.stop)
            except ShareLoginDenied as error:
                payload = (
                    {"worker_id": self.worker_id, "outcome": "cancelled"}
                    if state.stop.is_set()
                    else {"worker_id": self.worker_id, "outcome": "error", "error": str(error)}
                )
            except ShareLoginFailed as error:
                payload = (
                    {"worker_id": self.worker_id, "outcome": "cancelled"}
                    if state.stop.is_set()
                    else {"worker_id": self.worker_id, "outcome": "error", "error": str(error), "retry": True}
                )
            else:
                payload = (
                    {"worker_id": self.worker_id, "outcome": "cancelled"}
                    if state.stop.is_set()
                    else self._job_result(type_id, asset_path, settings, state.stop, metadata, state, asset_id)
                )
            self._send_result(state, asset_id, payload)
        finally:
            job_finished = False
            with self._jobs_lock:
                state.remaining_assets -= 1
                if state.remaining_assets == 0 and self._jobs.get(state.job_id) is state:
                    self._stop_progress(state)
                    del self._jobs[state.job_id]
                    job_finished = True
            if job_finished:
                self._notify_status(preserve=True)

    def _process_fs_request(
        self,
        request_id: str,
        path: str,
        include_files: bool,
        stop: threading.Event,
        has_slot: bool,
        purpose: Any = None,
        credentials: object = None,
    ) -> None:
        if not has_slot:
            if stop.is_set():
                return
            try:
                self._post(f"/worker/fs-requests/{request_id}/result", {"error": "busy"}, 10)
            except Exception:
                return
            return

        payload: dict[str, Any] | None = None
        try:
            if stop.is_set():
                return
            try:
                _ensure_share_logins(credentials, stop)
            except ShareLoginDenied:
                if stop.is_set():
                    return
                payload = {"error": "denied"}
            except ShareLoginFailed as error:
                if stop.is_set():
                    return
                payload = {"error": fs_listing.error_kind(error)}
            if stop.is_set():
                return

            if payload is None:
                listing_result: list[tuple[bool, Any]] = []
                listing_done = threading.Event()

                def list_directory() -> None:
                    try:
                        if purpose == "share_check":
                            fs_listing.check_folder(path)
                            listing_result.append((True, {"ok": True}))
                        else:
                            listing_result.append((True, fs_listing.list_local(path, include_files)))
                    except BaseException as error:
                        listing_result.append((False, error))
                    finally:
                        listing_done.set()

                listing_thread = threading.Thread(
                    target=list_directory,
                    name="marathon-worker-fs-listing",
                    daemon=True,
                )
                listing_thread.start()
                deadline = time.monotonic() + fs_listing_slot_timeout_s
                while not listing_done.is_set() and not stop.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    stop.wait(min(0.05, remaining))
                if stop.is_set() or not listing_done.is_set():
                    return
                succeeded, value = listing_result[0]
                payload = {"result": value} if succeeded else {"error": fs_listing.error_kind(value)}
        except BaseException as error:
            payload = {"error": fs_listing.error_kind(error)}
        finally:
            self._fs_listing_semaphore.release()

        if payload is None or stop.is_set():
            return
        try:
            self._post(f"/worker/fs-requests/{request_id}/result", payload, 10)
        except Exception:
            return

    def _start_fs_request(self, request: Mapping[str, Any], stop: threading.Event) -> None:
        request_id = request.get("id")
        path = request.get("path")
        include_files = request.get("include_files")
        purpose = request.get("purpose")
        credentials = request.get("credentials", [])
        if not isinstance(request_id, str) or not isinstance(path, str) or not isinstance(include_files, bool):
            return
        if stop.is_set():
            return
        has_slot = self._fs_listing_semaphore.acquire(blocking=False)
        thread = threading.Thread(
            target=self._process_fs_request,
            args=(request_id, path, include_files, stop, has_slot, purpose, credentials),
            name="marathon-worker-fs",
            daemon=True,
        )
        try:
            thread.start()
        except RuntimeError:
            if has_slot:
                self._fs_listing_semaphore.release()

    def _process_scan_request(
        self,
        request_id: str,
        path: str,
        recursive: bool,
        include: list[str],
        exclude: list[str],
        page_files: int,
        heartbeat_s: int,
        stop: threading.Event,
        has_slot: bool,
        credentials: object = None,
    ) -> None:
        scan_cancel = threading.Event()
        listing_done = threading.Event()
        last_activity_lock = threading.Lock()
        last_activity = [time.monotonic()]
        pages: queue.Queue[tuple[str, dict[str, Any], threading.Event | None]] = queue.Queue(maxsize=1)

        class ScanStop:
            def is_set(self) -> bool:
                return stop.is_set() or scan_cancel.is_set()

            def wait(self, timeout: float | None = None) -> bool:
                deadline = None if timeout is None else time.monotonic() + timeout
                while not self.is_set():
                    remaining = 0.05 if deadline is None else min(0.05, max(0.0, deadline - time.monotonic()))
                    if deadline is not None and remaining <= 0:
                        return self.is_set()
                    if stop.wait(remaining) or scan_cancel.wait(0):
                        return True
                return True

        scan_stop = ScanStop()
        heartbeat_thread: threading.Thread | None = None

        def touch_activity() -> None:
            with last_activity_lock:
                last_activity[0] = time.monotonic()

        def enqueue(kind: str, payload: dict[str, Any], ack: threading.Event | None = None) -> bool:
            while not scan_stop.is_set():
                try:
                    pages.put((kind, payload, ack), timeout=0.05)
                    return True
                except queue.Full:
                    continue
            return False

        def wait_for_ack(ack: threading.Event) -> bool:
            while not scan_stop.is_set():
                if ack.wait(0.05):
                    return True
            return False

        def list_pages(settings: WatchSettings) -> None:
            sequence = 0
            files: list[dict[str, Any]] = []
            try:
                for file_path, file_stat in iter_folder(settings, scan_stop):
                    if scan_stop.is_set():
                        return
                    files.append({"path": file_path, "size": file_stat.size, "mtime_ns": file_stat.mtime_ns})
                    if len(files) < page_files:
                        continue
                    ack = threading.Event()
                    if not enqueue("page", {"seq": sequence, "files": files, "done": False}, ack):
                        return
                    if not wait_for_ack(ack):
                        return
                    sequence += 1
                    files = []
                if scan_stop.is_set():
                    return
                enqueue("page", {"seq": sequence, "files": files, "done": True}, threading.Event())
            except ScanStopped:
                return
            except FolderUnavailable as error:
                enqueue("error", {"error": str(error)})
            except Exception as error:
                logger.exception("Fehler beim Auflisten für Scan %s", request_id)
                enqueue("error", {"error": str(error)})
            finally:
                listing_done.set()

        def send_payload(kind: str, payload: Mapping[str, Any]) -> bool:
            endpoint = "pages" if kind in ("page", "error") else "heartbeat"
            failures = 0
            while not scan_stop.is_set():
                status, _ = self._post_interruptible(
                    f"/worker/scan-requests/{request_id}/{endpoint}",
                    payload,
                    scan_page_timeout_s,
                    scan_stop,
                )
                if scan_stop.is_set():
                    return False
                if status is not None and 200 <= status < 300:
                    return True
                if status in (404, 409):
                    scan_cancel.set()
                    return False
                if status is None or (status is not None and 500 <= status < 600):
                    delay = scan_retry_delays_s[min(failures, len(scan_retry_delays_s) - 1)] if scan_retry_delays_s else 10
                    failures += 1
                    if scan_stop.wait(delay):
                        return False
                    continue
                logger.warning(
                    "Scan-Seite für Anfrage %s konnte nicht gesendet werden (HTTP %s)", request_id, status
                )
                scan_cancel.set()
                return False
            return False

        def send_heartbeats() -> None:
            try:
                while not scan_stop.is_set():
                    with last_activity_lock:
                        remaining = heartbeat_s - (time.monotonic() - last_activity[0])
                    if remaining > 0:
                        if scan_stop.wait(min(remaining, 0.1)):
                            return
                        continue
                    status, _ = self._post_interruptible(
                        f"/worker/scan-requests/{request_id}/heartbeat", {}, scan_page_timeout_s, scan_stop
                    )
                    if scan_stop.is_set():
                        return
                    if status is not None and 200 <= status < 300:
                        touch_activity()
                        continue
                    if status in (404, 409):
                        scan_cancel.set()
                        return
                    logger.warning("Lebenszeichen für Scan %s konnte nicht gesendet werden (HTTP %s)", request_id, status)
                    if scan_stop.wait(min(heartbeat_s, 5)):
                        return
            except Exception:
                logger.exception("Fehler beim Lebenszeichen für Scan %s", request_id)
                scan_cancel.set()

        try:
            if stop.is_set():
                return
            if has_slot:
                try:
                    _ensure_share_logins(credentials, stop)
                except (ShareLoginDenied, ShareLoginFailed) as error:
                    if not stop.is_set():
                        send_payload("error", {"error": str(error)})
                    return
                if stop.is_set():
                    return
            if not has_slot:
                if not send_payload("error", {
                    "error": f"Ordner antwortet nicht: {path} (vorherige Prüfung läuft noch)"
                }):
                    logger.warning("Scan-Fehler für Anfrage %s konnte nicht gesendet werden", request_id)
                return

            settings = WatchSettings(path, tuple(include), tuple(exclude), 0, recursive)
            heartbeat_thread = threading.Thread(
                target=send_heartbeats, name=f"marathon-worker-scan-heartbeat-{request_id}", daemon=True
            )
            listing_thread = threading.Thread(
                target=list_pages, args=(settings,), name=f"marathon-worker-scan-listing-{request_id}", daemon=True
            )
            heartbeat_thread.start()
            listing_thread.start()

            while not scan_stop.is_set():
                try:
                    kind, payload, ack = pages.get(timeout=0.05)
                except queue.Empty:
                    if not listing_done.is_set():
                        continue
                    try:
                        kind, payload, ack = pages.get_nowait()
                    except queue.Empty:
                        break
                if not send_payload(kind, payload):
                    break
                touch_activity()
                if ack is not None:
                    ack.set()
                if payload.get("done") is True or kind == "error":
                    break
        except Exception:
            logger.exception("Fehler beim Scan für Anfrage %s", request_id)
        finally:
            scan_cancel.set()
            if heartbeat_thread is not None:
                heartbeat_thread.join(timeout=0.2)
            if has_slot:
                self._scan_semaphore.release()
            with self._scan_request_ids_lock:
                self._scan_request_ids.discard(request_id)

    def _start_scan_request(self, request: Mapping[str, Any], stop: threading.Event) -> None:
        request_id = request.get("id")
        path = request.get("path")
        recursive = request.get("recursive")
        include = request.get("include")
        exclude = request.get("exclude")
        page_files = request.get("page_files")
        heartbeat_s = request.get("heartbeat_s")
        credentials = request.get("credentials", [])
        if (
            not isinstance(request_id, str) or not request_id
            or not isinstance(path, str) or not path
            or not isinstance(recursive, bool)
            or not isinstance(include, list) or not all(isinstance(value, str) for value in include)
            or not isinstance(exclude, list) or not all(isinstance(value, str) for value in exclude)
        ):
            return
        if type(page_files) is not int or page_files < 1:
            page_files = scan_default_page_files
        if type(heartbeat_s) is not int or heartbeat_s < 1:
            heartbeat_s = scan_default_heartbeat_s
        if stop.is_set():
            return
        with self._scan_request_ids_lock:
            if request_id in self._scan_request_ids:
                return
            self._scan_request_ids.add(request_id)
        has_slot = self._scan_semaphore.acquire(blocking=False)
        thread = threading.Thread(
            target=self._process_scan_request,
            args=(request_id, path, recursive, include, exclude, page_files, heartbeat_s, stop, has_slot, credentials),
            name="marathon-worker-scan",
            daemon=True,
        )
        try:
            thread.start()
        except RuntimeError:
            with self._scan_request_ids_lock:
                self._scan_request_ids.discard(request_id)
            if has_slot:
                self._scan_semaphore.release()

    def _handle_poll(self, response: Mapping[str, Any], stop: threading.Event) -> tuple[int | None, bool]:
        activity = False
        cancellations = response.get("cancel", [])
        for job_id in cancellations if isinstance(cancellations, list) else []:
            with self._jobs_lock:
                state = self._jobs.get(str(job_id))
                if state is not None and not state.stop.is_set():
                    state.stop.set()
                    activity = True
        fs_requests = response.get("fs", [])
        for request in fs_requests if isinstance(fs_requests, list) else []:
            if isinstance(request, Mapping):
                self._start_fs_request(request, stop)
        scan_requests = response.get("scan", [])
        for request in scan_requests if isinstance(scan_requests, list) else []:
            if isinstance(request, Mapping):
                self._start_scan_request(request, stop)
        jobs = response.get("jobs", [])
        if not self._available:
            return None, activity
        for offered in jobs if isinstance(jobs, list) else []:
            if stop.is_set():
                break
            if isinstance(offered, Mapping):
                exit_code, started = self._start_job(offered, stop)
                activity = activity or started
                if exit_code == 3:
                    return exit_code, activity
        return None, activity

    def _shutdown(self, stop: threading.Event) -> None:
        stop.set()
        with self._jobs_lock:
            jobs = list(self._jobs.values())
        threads: list[threading.Thread] = []
        for state in jobs:
            state.stop.set()
            threads.extend(state.threads)
        deadline = time.monotonic() + max(
            self.shutdown_timeout_s, self.host_stop_grace_s + self.host_kill_wait_s + 0.5
        )
        for thread in threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            thread.join(remaining)

    def run(self, stop: threading.Event) -> int:
        self._stop = stop
        if stop.is_set():
            return 0
        exit_code = 0
        self._start_callback_thread()
        try:
            status, registration = self._register(stop)
            if stop.is_set():
                return 0
            if status == 401:
                logger.error("Worker-Token ungültig")
                return 3
            if status is None:
                return 0
            poll_timeout_s = max(0.0, float(registration.get("poll_timeout_s", 0))) + 10.0
            while not stop.is_set():
                status, response = self._poll(poll_timeout_s, stop)
                if stop.is_set():
                    break
                if status == 401:
                    logger.error("Worker-Token ungültig")
                    exit_code = 3
                    break
                if status == 404 and response.get("detail") == "Worker unbekannt":
                    status, registration = self._register(stop)
                    if stop.is_set():
                        break
                    if status == 401:
                        logger.error("Worker-Token ungültig")
                        exit_code = 3
                        break
                    if status is not None:
                        poll_timeout_s = max(0.0, float(registration.get("poll_timeout_s", 0))) + 10.0
                    continue
                if status is not None and 200 <= status < 300:
                    poll_exit_code, activity = self._handle_poll(response, stop)
                    exit_code = poll_exit_code or exit_code
                    if exit_code == 3:
                        logger.error("Worker-Token ungültig")
                        break
                    if not activity and stop.wait(0.5):
                        break
        finally:
            self._shutdown(stop)
            self._stop_callback_thread()
        return exit_code
