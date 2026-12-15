import json
import subprocess
import sys
import threading
import time
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from datetime import datetime

import pytest

from marathon.client import app as client_app
from marathon.client.api import ApiError
from marathon.client.availability import Sample
from marathon.client.local_state import WorkerCredentials, load_credentials, save_credentials
from marathon.client.tools import ToolError
from marathon.worker import runtime as worker_runtime


class FakeTray:
    def __init__(self, on_open_settings, on_quit, *, on_link_browser=None, on_control=None):
        self.on_open_settings = on_open_settings
        self.on_quit = on_quit
        self.on_link_browser = on_link_browser
        self.on_control = on_control
        self.states = []
        self.status_condition = threading.Condition()
        self.started = threading.Event()
        self.stopped = threading.Event()

    def set_status(self, state):
        with self.status_condition:
            self.states.append(dict(state))
            self.status_condition.notify_all()

    def run(self):
        self.started.set()
        self.stopped.wait(4)

    def stop(self):
        self.stopped.set()

    def trigger_control(self, action):
        thread = threading.Thread(target=self.on_control, args=(action,), daemon=True)
        thread.start()
        return thread


class FakeApi:
    def __init__(self, token=None):
        self.token = token


class FakeRuntime:
    def __init__(self, *, behavior=None, **callbacks):
        self.callbacks = callbacks
        self.behavior = behavior
        self.started = threading.Event()
        self.finished = threading.Event()
        self.stop_received = None
        self.jobs = 0
        self.registered_capabilities = None

    def running_jobs(self):
        return self.jobs

    def run(self, stop):
        self.stop_received = stop
        self.registered_capabilities = self.callbacks.get("capabilities")
        self.started.set()
        try:
            if self.behavior is not None:
                return self.behavior(self, stop)
            stop.wait(4)
            return 0
        finally:
            self.finished.set()


class FakeTools:
    def __init__(self, sync_started, *, runtime_path=None, initial_pending=(), lifecycle=None, on_activate=None):
        self.sync_started = sync_started
        self.runtime_path = runtime_path if runtime_path is not None else Path("/fake/tools/marathon-runtime/old")
        self.pending_names = set(initial_pending)
        self.lifecycle = lifecycle if lifecycle is not None else []
        self.on_activate = on_activate
        self.on_sync = None
        self.activate_calls = 0
        self.sync_calls = 0
        self.active_version = "old"

    def sync(self, stop):
        self.sync_calls += 1
        self.sync_started.set()
        if self.on_sync is not None:
            self.on_sync(self)
        return SimpleNamespace(updated=sorted(self.pending_names), failed={})

    def pending(self):
        return frozenset(self.pending_names)

    def activate_pending(self):
        self.activate_calls += 1
        names = frozenset(self.pending_names)
        if self.on_activate is not None:
            self.on_activate(self)
        self.pending_names.clear()
        self.active_version = "new"
        self.lifecycle.append("activate")
        return names

    def tool_path(self, name):
        if self.runtime_path is None:
            raise ToolError(f"Zusatzprogramm fehlt: {name}")
        return self.runtime_path


class FakeUpdate:
    def __init__(self, is_blocking=False):
        self.is_blocking = is_blocking
        self.offers = []
        self.stopped = threading.Event()
        self.confirm_count = 0

    def blocks_jobs(self):
        return self.is_blocking

    def confirm_healthy(self):
        self.confirm_count += 1

    def offer(self, offer):
        self.offers.append(offer)

    def stop(self, timeout_s=5.0):
        self.stopped.set()


class FakeBridge:
    def start(self):
        return True

    def stop(self, timeout_s=2.0):
        pass


class Harness:
    def __init__(
        self, tmp_path, *, enroll_fn=None, runtime_behavior=None, sample=None,
        update_blocking=False, control_worker_fn=None,
    ):
        self.tmp_path = tmp_path
        self.enroll_calls = []
        self.delays = []
        self.sync_started = threading.Event()
        self.runtime_behavior = runtime_behavior
        self.sample_value = sample or Sample(datetime(2026, 11, 25, 12), None, 1, 1, None, ())
        self.tray = None
        self.runtime = None
        self.runtime_instances = []
        self.tools = None
        self.initial_pending = set()
        self.sync_behavior = None
        self.tools_on_activate = None
        self.runtime_path = Path("/fake/tools/marathon-runtime/old")
        self.lifecycle = []
        self.update = None
        self.api_tokens = []
        self.control_calls = []
        self.control_worker_fn = control_worker_fn or self._default_control_worker

        def api_factory(server_url, ssl_context, token=None):
            self.api_tokens.append(token)
            return FakeApi(token)

        def default_enroll(api, hostname, platform_name, client_version):
            self.enroll_calls.append((hostname, platform_name, client_version))
            return "worker_1", "token_1", True

        def runtime_factory(*args, **callbacks):
            self.lifecycle.append("runtime")
            self.runtime = FakeRuntime(behavior=self.runtime_behavior, **callbacks)
            self.runtime_instances.append(self.runtime)
            return self.runtime

        def update_factory(base, version, download, is_idle, request_restart):
            self.update = FakeUpdate(update_blocking)
            self.request_restart = request_restart
            return self.update

        def tool_factory(base, fetch_manifest, download):
            self.tools = FakeTools(
                self.sync_started,
                runtime_path=self.runtime_path,
                initial_pending=self.initial_pending,
                lifecycle=self.lifecycle,
                on_activate=self.tools_on_activate,
            )
            self.tools.on_sync = self.sync_behavior
            return self.tools

        def tray_factory(on_open_settings, on_quit, *, on_link_browser=None, on_control=None):
            self.tray = FakeTray(
                on_open_settings, on_quit, on_link_browser=on_link_browser, on_control=on_control
            )
            return self.tray

        def wait(stop, seconds):
            self.delays.append(seconds)
            if seconds >= 600:
                return stop.wait(4)
            return stop.wait(0.005)

        self.deps = client_app.ClientDeps(
            api_factory=api_factory,
            enroll_fn=enroll_fn or default_enroll,
            ssl_context_factory=lambda pem: object(),
            runtime_factory=runtime_factory,
            tray_factory=tray_factory,
            sensor_factory=lambda: type("Sensors", (), {"sample": lambda _self, _now: self.sample_value})(),
            tool_store_factory=tool_factory,
            update_manager_factory=update_factory,
            control_link_fn=lambda api: "https://settings.example/one-time",
            presence_token_fn=lambda api: "presence-token",
            local_link_fn=lambda api: "https://server.example/worker-presence?token=once",
            bridge_factory=lambda server_url, presence_fn, port: FakeBridge(),
            open_browser=lambda url: self.browser_urls.append(url),
            hostname=lambda: "host",
            platform_name=lambda: "Windows-test",
            now=lambda: datetime(2026, 11, 25, 12),
            monotonic=time.monotonic,
            wait=wait,
        )
        self.deps.control_worker_fn = self.control_worker_fn
        self.browser_urls = []

    def _default_control_worker(self, api, action):
        self.control_calls.append((api.token, action))
        return {
            "status": "ready", "approved": True, "available": True,
            "availability_reason": "", "running": 0,
        }


    def stop(self, code=0):
        assert self.tray is not None
        self.tray.on_quit()
        self.thread.join(3)
        assert not self.thread.is_alive()
        assert self.result == code


def start_harness(harness):
    thread = threading.Thread(
        target=lambda: setattr(
            harness,
            "result",
            client_app.run_client(
                harness.tmp_path,
                client_app.Bootstrap("https://server.example", "ca", "1.2.3"),
                harness.deps,
            ),
        ),
        daemon=True,
    )
    harness.thread = thread
    thread.start()
    deadline = time.monotonic() + 1
    while harness.tray is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert harness.tray is not None
    assert harness.tray.started.wait(1)
    return thread



def wait_runtime(harness):
    deadline = time.monotonic() + 2
    while harness.runtime is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert harness.runtime is not None
    assert harness.runtime.started.wait(1)
    return harness.runtime


def quit_harness(harness, expected=0):
    harness.tray.on_quit()
    harness.thread.join(3)
    assert not harness.thread.is_alive()
    assert harness.result == expected


def test_registration_backoff_and_client_error_notice(tmp_path, caplog):
    outcomes = iter([RuntimeError("offline"), ApiError(403, "not approved"), ("worker_1", "token_1", True)])
    calls = []

    def enroll(*args):
        calls.append(args)
        result = next(outcomes)
        if isinstance(result, BaseException):
            raise result
        return result

    harness = Harness(tmp_path, enroll_fn=enroll)
    start_harness(harness)
    wait_runtime(harness)
    assert harness.delays[:2] == [1, 60]
    assert len(calls) == 3
    assert "Worker-Anmeldung fehlgeschlagen: not approved" in caplog.text
    assert any(
        state.get("message") == "Anmeldung beim Server fehlgeschlagen"
        for state in harness.tray.states
    )
    assert load_credentials(tmp_path) == WorkerCredentials("https://server.example", "worker_1", "token_1")
    quit_harness(harness)


def test_registration_uses_full_backoff_schedule(tmp_path):
    calls = 0

    def enroll(*args):
        nonlocal calls
        calls += 1
        if calls <= 6:
            raise RuntimeError("temporary")
        return "worker_1", "token_1", True

    harness = Harness(tmp_path, enroll_fn=enroll)
    start_harness(harness)
    wait_runtime(harness)
    assert harness.delays[:6] == [1, 2, 5, 10, 30, 60]
    quit_harness(harness)


def test_saved_credentials_are_reused_and_server_mismatch_reenrolls(tmp_path):
    save_credentials(tmp_path, WorkerCredentials("https://server.example", "worker_1", "saved"))
    harness = Harness(tmp_path)
    start_harness(harness)
    wait_runtime(harness)
    assert harness.enroll_calls == []
    assert "saved" in harness.api_tokens
    quit_harness(harness)

    save_credentials(tmp_path, WorkerCredentials("https://other.example", "worker_old", "old"))
    second = Harness(tmp_path)
    start_harness(second)
    wait_runtime(second)
    assert len(second.enroll_calls) == 1
    assert load_credentials(tmp_path).server_url == "https://server.example"
    quit_harness(second)


def test_server_availability_rules_reach_evaluator_and_update_blocks_jobs(tmp_path):
    sample = Sample(datetime(2026, 11, 25, 12), None, 1, 1, None, ("editor.exe",))
    harness = Harness(tmp_path, sample=sample)
    start_harness(harness)
    wait_runtime(harness)
    runtime = harness.runtime
    deadline = time.monotonic() + 1
    while runtime.callbacks["availability"]() != (True, "") and time.monotonic() < deadline:
        time.sleep(0.005)
    assert runtime.callbacks["availability"]() == (True, "")
    runtime.callbacks["on_availability_config"]({"blocked_processes": ["editor.exe"]}, 1)
    deadline = time.monotonic() + 1
    while runtime.callbacks["availability"]()[0] and time.monotonic() < deadline:
        time.sleep(0.005)
    assert runtime.callbacks["availability"]() == (False, "Programm editor.exe aktiv")
    harness.update.is_blocking = True
    assert runtime.callbacks["availability"]() == (False, client_app.block_reason)
    quit_harness(harness)


def test_first_connected_status_confirms_healthy_once(tmp_path):
    def behavior(runtime, stop):
        runtime.callbacks["on_status"]({"connected": True, "status": "ready"})
        runtime.callbacks["on_status"]({"connected": True, "status": "ready"})
        stop.wait(4)
        return 0

    harness = Harness(tmp_path, runtime_behavior=behavior)
    start_harness(harness)
    wait_runtime(harness)
    deadline = time.monotonic() + 1
    while harness.update.confirm_count == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert harness.update.confirm_count == 1
    quit_harness(harness)


def test_exit_three_deletes_credentials_and_keeps_permanent_notice(tmp_path):
    callback_box = {}

    def behavior(runtime, stop):
        callback_box.update(runtime.callbacks)
        return 3

    save_credentials(tmp_path, WorkerCredentials("https://server.example", "worker_1", "token"))
    harness = Harness(tmp_path, runtime_behavior=behavior)
    start_harness(harness)
    wait_runtime(harness)
    deadline = time.monotonic() + 1
    while (
        load_credentials(tmp_path) is not None
        or not any(
            state.get("message", "").startswith("Worker wurde entfernt.")
            for state in harness.tray.states
        )
    ) and time.monotonic() < deadline:
        time.sleep(0.005)
    assert load_credentials(tmp_path) is None
    assert not harness.tray.stopped.is_set()
    assert any(state.get("message", "").startswith("Worker wurde entfernt.") for state in harness.tray.states)
    callback_box["on_status"]({"connected": True, "status": "ready"})
    assert harness.tray.states[-1]["message"].startswith("Worker wurde entfernt.")
    quit_harness(harness)


def test_settings_success_error_and_missing_credentials(tmp_path):
    harness = Harness(tmp_path)
    start_harness(harness)
    wait_runtime(harness)
    save_credentials(tmp_path, WorkerCredentials("https://server.example", "worker_1", "token"))
    harness.tray.on_open_settings()
    deadline = time.monotonic() + 1
    while not harness.browser_urls and time.monotonic() < deadline:
        time.sleep(0.005)
    assert harness.browser_urls == ["https://settings.example/one-time"]
    quit_harness(harness)

    error_harness = Harness(tmp_path)
    error_harness.deps.control_link_fn = lambda api: (_ for _ in ()).throw(ApiError(503, "unavailable"))
    start_harness(error_harness)
    wait_runtime(error_harness)
    error_harness.tray.on_open_settings()
    deadline = time.monotonic() + 1
    while not any("Worker-Einstellungen konnten" in state.get("message", "") for state in error_harness.tray.states) and time.monotonic() < deadline:
        time.sleep(0.005)
    assert any("Worker-Einstellungen konnten nicht geöffnet werden: unavailable" == state.get("message") for state in error_harness.tray.states)
    quit_harness(error_harness)

    missing_harness = Harness(tmp_path, runtime_behavior=lambda runtime, stop: 3)
    start_harness(missing_harness)
    wait_runtime(missing_harness)
    deadline = time.monotonic() + 1
    while load_credentials(tmp_path) is not None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert load_credentials(tmp_path) is None
    missing_harness.tray.on_open_settings()
    deadline = time.monotonic() + 1
    while not any(state.get("message") == "Noch nicht beim Server angemeldet" for state in missing_harness.tray.states) and time.monotonic() < deadline:
        time.sleep(0.005)
    assert any(state.get("message") == "Noch nicht beim Server angemeldet" for state in missing_harness.tray.states)
    quit_harness(missing_harness)


def test_quit_stops_runtime_and_worker_threads_within_three_seconds(tmp_path):
    harness = Harness(tmp_path)
    start_harness(harness)
    wait_runtime(harness)
    start = time.monotonic()
    quit_harness(harness)
    assert time.monotonic() - start <= 3
    assert harness.runtime.stop_received.is_set()
    assert harness.update.stopped.is_set()
    assert not any(thread.is_alive() for thread in threading.enumerate() if thread.name in {
        "marathon-client-main", "marathon-client-availability", "marathon-client-tools", "marathon-client-runtime"
    })


def test_update_restart_exits_with_restart_code(tmp_path):
    harness = Harness(tmp_path)
    start_harness(harness)
    wait_runtime(harness)
    harness.request_restart()
    harness.thread.join(3)
    assert not harness.thread.is_alive()
    assert harness.result == 10


def test_single_instance_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(client_app, "client_dir", lambda: tmp_path)
    first = client_app.SingleInstance(tmp_path)
    second = client_app.SingleInstance(tmp_path)
    assert first.acquire()
    assert client_app.is_client_running()
    assert not second.acquire()
    first.release()
    assert not client_app.is_client_running()
    assert second.acquire()
    second.release()


def test_temporary_notice_survives_status_expires_and_can_be_replaced(tmp_path, monkeypatch):
    clock = [100.0]
    timers = []

    class FakeTimer:
        def __init__(self, interval, function, args=()):
            self.interval = interval
            self.function = function
            self.args = args
            self.daemon = False
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

        def fire(self):
            self.function(*self.args)

    monkeypatch.setattr(client_app.threading, "Timer", FakeTimer)
    enroll_calls = 0

    def enroll(*args):
        nonlocal enroll_calls
        enroll_calls += 1
        if enroll_calls == 1:
            raise ApiError(403, "not approved")
        return "worker_1", "token_1", True

    harness = Harness(tmp_path, enroll_fn=enroll)
    harness.deps.monotonic = lambda: clock[0]
    start_harness(harness)
    runtime = wait_runtime(harness)
    expected = "Anmeldung beim Server fehlgeschlagen"
    runtime.callbacks["on_status"]({"connected": True, "status": "ready"})
    assert harness.tray.states[-1]["message"] == expected

    clock[0] = 131.0
    timers[-1].fire()
    assert harness.tray.states[-1].get("message") == "Laufzeit fehlt"

    harness.deps.control_link_fn = lambda api: (_ for _ in ()).throw(ApiError(503, "unavailable"))
    harness.tray.on_open_settings()
    replacement = "Worker-Einstellungen konnten nicht geöffnet werden: unavailable"
    assert harness.tray.states[-1]["message"] == replacement
    runtime.callbacks["on_status"]({"connected": True, "status": "ready"})
    assert harness.tray.states[-1]["message"] == replacement
    quit_harness(harness)


def test_shutdown_during_registration_wait_is_cancellable(tmp_path):
    def enroll(*args):
        raise RuntimeError("offline")

    harness = Harness(tmp_path, enroll_fn=enroll)
    start_harness(harness)
    deadline = time.monotonic() + 1
    while not harness.delays and time.monotonic() < deadline:
        time.sleep(0.005)
    assert harness.delays
    start = time.monotonic()
    quit_harness(harness)
    assert time.monotonic() - start <= 3
    assert load_credentials(tmp_path) is None


@pytest.mark.parametrize(
    ("rejected", "expected_message"),
    [
        ("Dev-Server nimmt keine Worker-Clients an", "Anmeldung beim Server fehlgeschlagen"),
        (None, "Laufzeit fehlt"),
    ],
)
def test_status_rejection_uses_temporary_tray_notice(tmp_path, rejected, expected_message, caplog):
    harness = Harness(tmp_path)
    start_harness(harness)
    runtime = wait_runtime(harness)
    state = {"connected": False, "status": None}
    if rejected is not None:
        state["rejected"] = rejected

    runtime.callbacks["on_status"](state)

    assert harness.tray.states[-1].get("message") == expected_message
    if rejected is not None:
        assert rejected in caplog.text
    quit_harness(harness)


def test_host_command_uses_active_runtime_python(tmp_path, monkeypatch):
    harness = Harness(tmp_path)
    harness.runtime_path = PureWindowsPath(r"C:\Worker\tools\marathon-runtime\old")
    monkeypatch.setattr(client_app, "worker_capabilities", lambda _host_command: ["transcode", "watchfolder"])

    start_harness(harness)
    runtime = wait_runtime(harness)

    assert runtime.callbacks["host_command"]() == [
        r"C:\Worker\tools\marathon-runtime\old\python\python.exe",
        "-m",
        "marathon.worker.module_host",
    ]
    assert runtime.callbacks["tool_path"]("marathon-runtime") == harness.tools.tool_path("marathon-runtime")
    quit_harness(harness)


def test_runtime_capabilities_use_catalog_and_include_watchfolder(tmp_path, monkeypatch):
    commands = []

    def run_catalog(command, **kwargs):
        commands.append((command, kwargs))
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps({"version": "1.2.3", "capabilities": ["transcode"]}),
            stderr="",
        )

    monkeypatch.setattr(worker_runtime.subprocess, "run", run_catalog)
    harness = Harness(tmp_path)
    harness.runtime_path = PureWindowsPath(r"C:\Worker\tools\marathon-runtime\active")

    start_harness(harness)
    runtime = wait_runtime(harness)

    assert runtime.registered_capabilities == ["transcode", "watchfolder"]
    assert commands[0][0] == [
        r"C:\Worker\tools\marathon-runtime\active\python\python.exe",
        "-m",
        "marathon.worker.module_host",
        "--catalog",
    ]
    assert commands[0][1]["timeout"] == 30.0
    quit_harness(harness)


def test_missing_runtime_falls_back_and_sets_tray_status(tmp_path):
    harness = Harness(tmp_path)
    harness.runtime_path = None

    start_harness(harness)
    runtime = wait_runtime(harness)

    assert runtime.registered_capabilities == ["watchfolder"]
    assert any(state.get("message") == "Laufzeit fehlt" for state in harness.tray.states)
    quit_harness(harness)


def _report_maintenance_status(runtime, running):
    runtime.callbacks["on_status"]({
        "connected": True,
        "status": "ready",
        "approved": True,
        "available": False,
        "reason": "Zusatzprogramme werden aktualisiert",
        "running": running,
    })


def _wait_for_maintenance(runtime, stop):
    deadline = time.monotonic() + 2
    while not stop.is_set() and time.monotonic() < deadline:
        if runtime.callbacks["availability"]() == (False, "Zusatzprogramme werden aktualisiert"):
            return True
        stop.wait(0.005)
    return False


def test_runtime_change_recomputes_capabilities_on_next_register(tmp_path, monkeypatch):
    pending_created = threading.Event()
    harness = Harness(tmp_path)

    def stage_runtime(tools):
        if not tools.pending_names:
            tools.pending_names.add("marathon-runtime")
            pending_created.set()

    harness.sync_behavior = stage_runtime
    harness.runtime_path = PureWindowsPath(r"C:\Worker\tools\marathon-runtime\active")

    def capabilities(host_command):
        host_command()
        return [f"catalog-{harness.tools.active_version}", "watchfolder"]

    monkeypatch.setattr(client_app, "worker_capabilities", capabilities)

    def runtime_behavior(runtime, stop):
        if len(harness.runtime_instances) == 1:
            assert pending_created.wait(2)
            assert _wait_for_maintenance(runtime, stop)
            _report_maintenance_status(runtime, 0)
        stop.wait(4)
        return 0

    harness.runtime_behavior = runtime_behavior
    start_harness(harness)
    wait_runtime(harness)
    deadline = time.monotonic() + 3
    while len(harness.runtime_instances) < 2 and time.monotonic() < deadline:
        time.sleep(0.005)

    assert len(harness.runtime_instances) >= 2
    first, second = harness.runtime_instances[:2]
    assert first.registered_capabilities == ["catalog-old", "watchfolder"]
    assert second.registered_capabilities == ["catalog-new", "watchfolder"]
    assert first.finished.is_set()
    assert harness.tools.activate_calls == 1
    quit_harness(harness)


def test_tool_update_waits_for_host_and_blocks_new_hosts_during_activation(tmp_path):
    pending_created = threading.Event()
    busy_seen = threading.Event()
    harness = Harness(tmp_path)

    def stage_runtime(tools):
        if not tools.pending_names:
            tools.pending_names.add("marathon-runtime")
            pending_created.set()

    harness.sync_behavior = stage_runtime

    def activated(tools):
        tools.activated_after_runtime_stopped = harness.runtime_instances[0].finished.is_set()

    harness.tools_on_activate = activated

    def runtime_behavior(runtime, stop):
        if len(harness.runtime_instances) == 1:
            assert pending_created.wait(2)
            assert _wait_for_maintenance(runtime, stop)
            runtime.jobs = 1
            runtime.callbacks["host_start_available"] = runtime.callbacks["availability"]()[0]
            _report_maintenance_status(runtime, 1)
            busy_seen.set()
            stop.wait(0.1)
            runtime.activation_was_deferred = harness.tools.activate_calls == 0
            runtime.jobs = 0
            _report_maintenance_status(runtime, 0)
        stop.wait(4)
        return 0

    harness.runtime_behavior = runtime_behavior
    start_harness(harness)
    first = wait_runtime(harness)
    assert busy_seen.wait(2)
    deadline = time.monotonic() + 3
    while harness.tools.activate_calls == 0 and time.monotonic() < deadline:
        time.sleep(0.005)

    assert first.callbacks["host_start_available"] is False
    assert first.activation_was_deferred is True
    assert first.finished.is_set()
    assert harness.tools.activated_after_runtime_stopped is True
    assert harness.tools.activate_calls == 1
    quit_harness(harness)


def test_quit_during_maintenance_keeps_pending_versions(tmp_path):
    pending_created = threading.Event()
    harness = Harness(tmp_path)

    def stage_runtime(tools):
        if not tools.pending_names:
            tools.pending_names.add("marathon-runtime")
            pending_created.set()

    harness.sync_behavior = stage_runtime

    def runtime_behavior(runtime, stop):
        assert pending_created.wait(2)
        assert _wait_for_maintenance(runtime, stop)
        stop.wait(4)
        return 0

    harness.runtime_behavior = runtime_behavior
    start_harness(harness)
    runtime = wait_runtime(harness)
    deadline = time.monotonic() + 2
    while not any(state.get("message") == "Zusatzprogramme werden aktualisiert" for state in harness.tray.states) and time.monotonic() < deadline:
        time.sleep(0.005)
    assert any(state.get("message") == "Zusatzprogramme werden aktualisiert" for state in harness.tray.states)

    started = time.monotonic()
    quit_harness(harness)

    assert time.monotonic() - started <= 3
    assert harness.tools.pending() == frozenset({"marathon-runtime"})
    assert harness.tools.activate_calls == 0
    assert runtime.stop_received.is_set()


def test_pending_versions_activate_on_start(tmp_path):
    harness = Harness(tmp_path)
    harness.initial_pending = {"marathon-runtime"}

    start_harness(harness)
    runtime = wait_runtime(harness)

    assert harness.lifecycle[:2] == ["activate", "runtime"]
    assert harness.tools.activate_calls == 1
    assert runtime.registered_capabilities is not None
    quit_harness(harness)


def test_client_does_not_import_marathon_modules():
    code = (
        "import sys, marathon.client.app, marathon.worker.runtime; "
        "bad=[m for m in sys.modules if m == 'marathon.modules' or m.startswith('marathon.modules.')]; "
        "print(bad); raise SystemExit(1 if bad else 0)"
    )
    completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert completed.stdout.strip() == "[]"


def test_maintenance_retries_when_server_never_acknowledges(tmp_path, monkeypatch):
    pending_created = threading.Event()
    harness = Harness(tmp_path)
    monkeypatch.setattr(client_app, "_maintenance_ack_timeout_s", 0.05, raising=False)

    def stage_runtime(tools):
        if not tools.pending_names:
            tools.pending_names.add("marathon-runtime")
            pending_created.set()

    def wait(stop, seconds):
        if seconds >= 600:
            return False
        return stop.wait(min(seconds, 0.01))

    harness.sync_behavior = stage_runtime
    harness.deps.wait = wait

    def runtime_behavior(runtime, stop):
        assert pending_created.wait(2)
        assert _wait_for_maintenance(runtime, stop)
        stop.wait(4)
        return 0

    harness.runtime_behavior = runtime_behavior
    start_harness(harness)
    try:
        wait_runtime(harness)
        deadline = time.monotonic() + 2
        while harness.tools.sync_calls < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert harness.tools.sync_calls >= 2
        assert harness.tools.pending() == frozenset({"marathon-runtime"})
        assert len(harness.runtime_instances) == 1
    finally:
        quit_harness(harness)


def test_activation_error_retries_before_runtime_restart(tmp_path):
    pending_created = threading.Event()
    fail_once = [True]
    harness = Harness(tmp_path)

    def stage_runtime(tools):
        if not tools.pending_names:
            tools.pending_names.add("marathon-runtime")
            pending_created.set()

    def fail_first_activation(_tools):
        if fail_once[0]:
            fail_once[0] = False
            raise OSError("temporary activation failure")

    harness.sync_behavior = stage_runtime
    harness.tools_on_activate = fail_first_activation

    def runtime_behavior(runtime, stop):
        if len(harness.runtime_instances) == 1:
            assert pending_created.wait(2)
            assert _wait_for_maintenance(runtime, stop)
            _report_maintenance_status(runtime, 0)
        stop.wait(4)
        return 0

    harness.runtime_behavior = runtime_behavior
    start_harness(harness)
    try:
        wait_runtime(harness)
        deadline = time.monotonic() + 3
        while len(harness.runtime_instances) < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert len(harness.runtime_instances) == 2
        assert harness.tools.activate_calls == 2
        assert harness.tools.pending() == frozenset()
        assert harness.lifecycle[-2:] == ["activate", "runtime"]
    finally:
        quit_harness(harness)


def test_tray_control_success_merges_worker_state_and_preserves_running_jobs(tmp_path):
    harness = Harness(tmp_path)
    start_harness(harness)
    runtime = wait_runtime(harness)
    runtime.callbacks["on_status"]({
        "connected": False, "status": "ready", "approved": True,
        "available": True, "running": 3, "local_metric": "retained",
    })
    previous_message = harness.tray.states[-1].get("message")

    action_thread = harness.tray.trigger_control("stop-now")
    action_thread.join(1)

    assert not action_thread.is_alive()
    assert harness.control_calls == [("token_1", "stop-now")]
    current = harness.tray.states[-1]
    assert current["connected"] is True
    assert current["status"] == "ready"
    assert current["approved"] is True
    assert current["available"] is True
    assert current["reason"] == ""
    assert current["running"] == 3
    assert current["local_metric"] == "retained"
    assert current.get("message") == previous_message
    quit_harness(harness)


def test_tray_control_failure_shows_temporary_notice(tmp_path, monkeypatch):
    timers = []

    class FakeTimer:
        def __init__(self, interval, _function, args=()):
            self.interval = interval
            self.args = args
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            pass

    monkeypatch.setattr(client_app.threading, "Timer", FakeTimer)

    def fail(_api, _action):
        raise ApiError(409, "Worker-Konflikt")

    harness = Harness(tmp_path, control_worker_fn=fail)
    start_harness(harness)
    wait_runtime(harness)
    action_thread = harness.tray.trigger_control("start")
    action_thread.join(1)

    assert not action_thread.is_alive()
    assert harness.tray.states[-1]["message"] == "Aktion fehlgeschlagen: Worker-Konflikt"
    assert timers[-1].interval == 30.0
    quit_harness(harness)


def test_older_control_response_does_not_replace_newer_poll_status(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def slow_control(_api, _action):
        started.set()
        assert release.wait(2)
        return {
            "status": "ready", "approved": True, "available": True,
            "availability_reason": "veralteter Status",
        }

    harness = Harness(tmp_path, control_worker_fn=slow_control)
    start_harness(harness)
    runtime = wait_runtime(harness)
    runtime.callbacks["on_status"]({
        "connected": True, "status": "ready", "approved": True,
        "available": True, "running": 1,
    })
    action_thread = harness.tray.trigger_control("stop-drain")
    assert started.wait(1)
    runtime.callbacks["on_status"]({
        "connected": True, "status": "draining", "approved": True,
        "available": False, "reason": "neuer Poll", "running": 2,
    })
    release.set()
    action_thread.join(1)

    assert not action_thread.is_alive()
    assert harness.tray.states[-1]["status"] == "draining"
    assert harness.tray.states[-1]["reason"] == "neuer Poll"
    assert harness.tray.states[-1]["running"] == 2
    quit_harness(harness)


def test_quit_does_not_wait_for_control_action_and_discards_late_response(tmp_path):
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def hanging_control(_api, _action):
        started.set()
        release.wait(3)
        finished.set()
        return {
            "status": "ready", "approved": True, "available": True,
            "availability_reason": "late",
        }

    harness = Harness(tmp_path, control_worker_fn=hanging_control)
    start_harness(harness)
    wait_runtime(harness)
    action_thread = harness.tray.trigger_control("start")
    assert started.wait(1)
    before_quit = len(harness.tray.states)
    quit_harness(harness)
    assert action_thread.is_alive() and action_thread.daemon
    release.set()
    assert finished.wait(1)
    action_thread.join(1)
    assert len(harness.tray.states) == before_quit


def test_changed_availability_is_published_once_without_replacing_status(tmp_path):
    harness = Harness(tmp_path)
    sample_condition = threading.Condition()
    sample_count = 0
    successful_sample_count = 0
    raise_sensor_error = True

    class Sensors:
        def sample(self, _now):
            nonlocal sample_count, successful_sample_count
            with sample_condition:
                sample_count += 1
                current_error = raise_sensor_error
                if not current_error:
                    successful_sample_count += 1
                sample_condition.notify_all()
            if current_error:
                raise OSError("sensor unavailable")
            return Sample(datetime(2026, 11, 25, 12), None, 1, 1, None, ())

    harness.deps.sensor_factory = Sensors
    start_harness(harness)
    try:
        runtime = wait_runtime(harness)
        with sample_condition:
            assert sample_condition.wait_for(lambda: sample_count >= 1, timeout=2)
        runtime.callbacks["on_status"]({
            "connected": True,
            "status": "ready",
            "approved": True,
            "available": False,
            "reason": "previous measurement",
            "running": 0,
            "rejected": None,
        })
        with harness.tray.status_condition:
            assert harness.tray.status_condition.wait_for(
                lambda: any(
                    state.get("available") is False
                    and state.get("reason") == "previous measurement"
                    and state.get("status") == "ready"
                    for state in harness.tray.states
                ),
                timeout=2,
            )
        with sample_condition:
            before_success_count = successful_sample_count
            before_count = sample_count
        changed_at = time.monotonic()
        raise_sensor_error = False
        with sample_condition:
            assert sample_condition.wait_for(
                lambda: successful_sample_count > before_success_count, timeout=2
            )
        with harness.tray.status_condition:
            assert harness.tray.status_condition.wait_for(
                lambda: any(
                    state.get("available") is True
                    and state.get("reason") == ""
                    and state.get("status") == "ready"
                    for state in harness.tray.states
                ),
                timeout=2,
            )
        assert time.monotonic() - changed_at <= 2
        published_count = len(harness.tray.states)
        with sample_condition:
            assert sample_condition.wait_for(lambda: sample_count >= before_count + 3, timeout=2)
        assert len(harness.tray.states) == published_count
    finally:
        quit_harness(harness)
