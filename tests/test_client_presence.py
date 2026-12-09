import logging
import sys
import threading
import time
import types
from pathlib import Path

from marathon.client import app as client_app
from marathon.client.api import ApiError, request_local_link, request_presence_token
from marathon.client.availability import Sample
from marathon.client.tray import TrayController


class FakeApi:
    def __init__(self, token=None):
        self.token = token
        self.calls = []

    def post_json(self, path, payload=None):
        self.calls.append((path, payload))
        if path == "/api/v1/worker/presence-token":
            return {"presence_token": "presence-1", "expires_at": "ignored"}
        if path == "/api/v1/worker/local-link":
            return {"url": "https://server.example/worker-presence?token=once"}
        raise AssertionError(path)


def test_presence_and_local_link_api_requests():
    api = FakeApi("worker-token")
    assert request_presence_token(api) == "presence-1"
    assert request_local_link(api) == "https://server.example/worker-presence?token=once"
    assert [path for path, _payload in api.calls] == [
        "/api/v1/worker/presence-token", "/api/v1/worker/local-link"
    ]


class FakeTray:
    def __init__(self, on_open_settings, on_quit, *, on_link_browser=None):
        self.on_open_settings = on_open_settings
        self.on_quit = on_quit
        self.on_link_browser = on_link_browser
        self.started = threading.Event()
        self.stopped = threading.Event()
        self.statuses = []

    def set_status(self, status):
        self.statuses.append(dict(status))

    def run(self):
        self.started.set()
        self.stopped.wait(3)

    def stop(self):
        self.stopped.set()


class FakeRuntime:
    def __init__(self, behavior=None, **callbacks):
        self.behavior = behavior
        self.callbacks = callbacks
        self.started = threading.Event()

    def running_jobs(self):
        return 0

    def run(self, stop):
        self.started.set()
        if self.behavior:
            return self.behavior(self, stop)
        stop.wait(3)
        return 0


class FakeUpdate:
    def stop(self, timeout_s=2.0):
        pass

    def blocks_jobs(self):
        return False

    def offer(self, _offer):
        pass

    def confirm_healthy(self):
        pass


class FakeTools:
    def sync(self, stop):
        stop.wait(3)
        return type("Result", (), {"updated": [], "failed": {}})()

    def pending(self):
        return frozenset()

    def activate_pending(self):
        return frozenset()

    def tool_path(self, name):
        return Path("/fake") / name

    def tool_path(self, name):
        return Path("/fake") / name


class Harness:
    def __init__(self, tmp_path, *, token_results=None, wait_hook=None, bridge_start=True, bridge_stop_error=None,
                 bridge_factory_error=None, bridge_start_error=None, runtime_behavior=None,
                 link_result="https://server.example/worker-presence?token=once"):
        self.tmp_path = tmp_path
        self.tray = None
        self.bridge = None
        self.bridge_stopped = False
        self.presence_fn = None
        self.token_calls = []
        self.wait_calls = []
        self.browser_urls = []
        self.notices = []
        self.runtime = None
        self.token_results = list(token_results or ["presence-token"])
        self.wait_hook = wait_hook
        self.bridge_start = bridge_start
        self.bridge_stop_error = bridge_stop_error
        self.bridge_factory_error = bridge_factory_error
        self.bridge_start_error = bridge_start_error
        self.runtime_behavior = runtime_behavior
        self.link_result = link_result
        self.enroll_calls = []

        def api_factory(_server_url, _ssl_context, token=None):
            return FakeApi(token)

        def token_fn(api):
            self.token_calls.append(api)
            result = self.token_results.pop(0) if self.token_results else "presence-token"
            if isinstance(result, BaseException):
                raise result
            return result

        def bridge_factory(server_url, presence_fn, port):
            if self.bridge_factory_error:
                raise self.bridge_factory_error
            self.presence_fn = presence_fn
            self.bridge = type("FakeBridge", (), {})()
            self.bridge.server_url = server_url
            self.bridge.presence_fn = presence_fn
            self.bridge.port = port

            def start():
                if self.bridge_start_error:
                    raise self.bridge_start_error
                return self.bridge_start

            def stop(timeout_s=2.0):
                self.stop_timeout = timeout_s
                if self.bridge_stop_error:
                    raise self.bridge_stop_error
                self.bridge_stopped = True

            self.bridge.start = start
            self.bridge.stop = stop
            return self.bridge

        def runtime_factory(*args, **callbacks):
            self.runtime = FakeRuntime(self.runtime_behavior, **callbacks)
            return self.runtime

        def tray_factory(on_open_settings, on_quit, *, on_link_browser=None):
            self.tray = FakeTray(on_open_settings, on_quit, on_link_browser=on_link_browser)
            return self.tray

        def wait(stop, seconds):
            self.wait_calls.append(seconds)
            if self.wait_hook is not None and seconds in (240, 10):
                return self.wait_hook(stop, seconds)
            return stop.wait(0.01)

        self.deps = client_app.ClientDeps(
            api_factory=api_factory,
            enroll_fn=lambda *_args: ("worker-1", "worker-token", True),
            ssl_context_factory=lambda _pem: object(),
            runtime_factory=runtime_factory,
            tray_factory=tray_factory,
            sensor_factory=lambda: type(
                "Sensors",
                (),
                {"sample": lambda *_args: Sample(None, None, 1, 1, None, ())},
            )(),
            tool_store_factory=lambda *_args: FakeTools(),
            update_manager_factory=lambda *_args, **_kwargs: FakeUpdate(),
            wait=wait,
            presence_token_fn=token_fn,
            local_link_fn=lambda _api: self._link_result(),
            bridge_factory=bridge_factory,
            open_browser=self.browser_urls.append,
            monotonic=lambda: getattr(self, "clock", 100.0),
        )

    def _link_result(self):
        if isinstance(self.link_result, BaseException):
            raise self.link_result
        return self.link_result

    def start(self, *, wait_runtime=True):
        self.thread = threading.Thread(
            target=lambda: setattr(
                self,
                "result",
                client_app.run_client(
                    self.tmp_path,
                    client_app.Bootstrap("https://server.example", "ca", "1.2.3"),
                    self.deps,
                ),
            ),
            daemon=True,
        )
        self.thread.start()
        deadline = time.monotonic() + 2
        while self.tray is None and time.monotonic() < deadline:
            time.sleep(0.005)
        assert self.tray is not None
        assert self.tray.started.wait(1)
        if wait_runtime:
            self.wait_runtime()

    def wait_runtime(self):
        deadline = time.monotonic() + 2
        while self.runtime is None and time.monotonic() < deadline:
            time.sleep(0.005)
        assert self.runtime is not None
        assert self.runtime.started.wait(1)

    def stop(self):
        self.tray.on_quit()
        self.thread.join(3)
        assert not self.thread.is_alive()
        assert self.result == 0


def _presence_or_none(harness):
    return harness.presence_fn()


def test_bridge_presence_is_unavailable_before_token_then_contains_worker_and_token(tmp_path):
    harness = Harness(tmp_path)
    token_release = threading.Event()
    token_started = threading.Event()

    def delayed_token(_api):
        token_started.set()
        token_release.wait(2)
        return "presence-token"

    harness.deps.presence_token_fn = delayed_token
    harness.start()
    assert token_started.wait(1)
    assert _presence_or_none(harness) is None
    token_release.set()
    deadline = time.monotonic() + 1
    while _presence_or_none(harness) is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert _presence_or_none(harness) == {"worker_id": "worker-1", "presence_token": "presence-token"}
    harness.stop()


def test_presence_token_is_never_logged(tmp_path, caplog):
    secret = "sensitive-presence-token"
    harness = Harness(tmp_path, token_results=[secret])
    with caplog.at_level(logging.DEBUG):
        harness.start()
        deadline = time.monotonic() + 1
        presence = None
        while presence is None and time.monotonic() < deadline:
            presence = _presence_or_none(harness)
            if presence is None:
                time.sleep(0.005)
        assert presence == {"worker_id": "worker-1", "presence_token": secret}
        harness.stop()
    assert secret not in caplog.text


def test_presence_refresh_waits_240_seconds(tmp_path):
    second_token = threading.Event()

    def wait_hook(stop, seconds):
        if seconds == 240 and not hasattr(wait_hook, "refreshed"):
            wait_hook.refreshed = True
            return False
        if len(harness.token_calls) >= 2:
            second_token.set()
        return stop.wait(1)

    harness = Harness(tmp_path, token_results=["first", "second"], wait_hook=wait_hook)
    harness.start()
    assert second_token.wait(1)
    deadline = time.monotonic() + 1
    while len(harness.token_calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert len(harness.token_calls) >= 2
    assert 240 in harness.wait_calls
    harness.stop()


def test_presence_failure_retries_after_10_seconds(tmp_path):
    retry_seen = threading.Event()

    def wait_hook(stop, seconds):
        if seconds == 10:
            return False
        if len(harness.token_calls) >= 2:
            retry_seen.set()
        return stop.wait(1)

    harness = Harness(tmp_path, token_results=[ApiError(503, "offline"), "renewed"], wait_hook=wait_hook)
    harness.start()
    assert retry_seen.wait(1)
    assert [delay for delay in harness.wait_calls if delay in (10, 240)][:2] == [10, 240]
    assert _presence_or_none(harness)["presence_token"] == "renewed"
    harness.stop()


def test_expired_presence_token_is_not_returned(tmp_path):
    harness = Harness(tmp_path)
    harness.start()
    assert _presence_or_none(harness) is not None
    harness.clock = 401.0
    assert _presence_or_none(harness) is None
    harness.stop()


def test_shutdown_during_presence_wait_stops_bridge_and_thread(tmp_path):
    entered_wait = threading.Event()

    def wait_hook(stop, _seconds):
        entered_wait.set()
        return stop.wait(10)

    harness = Harness(tmp_path, wait_hook=wait_hook)
    harness.start()
    assert entered_wait.wait(1)
    started = time.monotonic()
    harness.stop()
    assert time.monotonic() - started < 1
    assert harness.bridge_stopped
    assert harness.stop_timeout == 2.0
    assert not any(t.name == "marathon-client-presence" and t.is_alive() for t in threading.enumerate())


def test_bridge_start_failure_does_not_stop_worker(tmp_path):
    harness = Harness(tmp_path, bridge_start=False)
    harness.start()
    assert harness.runtime.started.is_set()
    harness.stop()


def test_bridge_stop_error_is_logged_and_shutdown_continues(tmp_path, caplog):
    harness = Harness(tmp_path, bridge_stop_error=RuntimeError("bridge stop failed"))
    harness.start()
    with caplog.at_level(logging.ERROR, logger="marathon.client.app"):
        harness.stop()
    assert "Loopback-Bridge konnte nicht beendet werden" in caplog.text
    assert harness.result == 0


def test_link_browser_opens_url_and_shows_missing_or_api_error_notice(tmp_path):
    harness = Harness(tmp_path)
    harness.start()
    harness.tray.on_link_browser()
    assert harness.browser_urls == ["https://server.example/worker-presence?token=once"]
    harness.stop()

    error = Harness(tmp_path, link_result=ApiError(503, "server offline"))
    error.start()
    error.tray.on_link_browser()
    assert "Browser konnte nicht verbunden werden: server offline" in [s.get("message") for s in error.tray.statuses]
    error.stop()


def test_link_browser_without_login_shows_notice(tmp_path):
    harness = Harness(tmp_path)
    # Exercise the tray callback before registration has necessarily completed by
    # replacing enrollment with a controlled wait.
    gate = threading.Event()
    def delayed_enroll(*_args):
        gate.wait(2)
        return "worker-1", "worker-token", True

    harness.deps.enroll_fn = delayed_enroll
    harness.start(wait_runtime=False)
    harness.tray.on_link_browser()
    assert any("Noch nicht beim Server angemeldet" == s.get("message") for s in harness.tray.statuses)
    gate.set()
    harness.wait_runtime()
    harness.stop()


def test_token_rejection_clears_presence_state(tmp_path):
    harness = Harness(tmp_path, runtime_behavior=lambda _runtime, _stop: 3)
    harness.start()
    deadline = time.monotonic() + 1
    while _presence_or_none(harness) is not None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert _presence_or_none(harness) is None
    harness.stop()


class FakeMenu:
    SEPARATOR = object()

    def __init__(self, *items):
        self.items = items


class FakeMenuItem:
    def __init__(self, text, action=None, **_kwargs):
        self.text = text
        self.action = action


class FakeTrayIcon:
    def __init__(self, _name, _image, _title, menu):
        self.menu = menu
        self.stopped = threading.Event()

    def run(self):
        self.stopped.wait(2)

    def stop(self):
        self.stopped.set()


def test_tray_link_menu_is_optional_and_runs_in_deduplicated_thread(monkeypatch):
    pystray = types.ModuleType("pystray")
    pystray.Menu = FakeMenu
    pystray.MenuItem = FakeMenuItem
    pystray.Icon = FakeTrayIcon
    monkeypatch.setitem(sys.modules, "pystray", pystray)

    entered = threading.Event()
    release = threading.Event()
    calls = []

    def link_browser():
        calls.append(threading.current_thread())
        entered.set()
        release.wait(1)

    controller = TrayController(lambda: None, lambda: None, on_link_browser=link_browser)
    run_thread = threading.Thread(target=controller.run)
    run_thread.start()
    deadline = time.monotonic() + 1
    while controller._icon is None and time.monotonic() < deadline:
        time.sleep(0.005)
    menu = controller._icon.menu
    assert [item.text for item in menu.items if isinstance(item, FakeMenuItem)][:2] == [
        "Worker-Einstellungen öffnen", "Mit diesem Browser verbinden"
    ]
    link_item = menu.items[1]
    link_item.action(controller._icon, link_item)
    assert entered.wait(1)
    link_item.action(controller._icon, link_item)
    assert len(calls) == 1
    assert calls[0].name == "marathon-worker-link"
    assert calls[0].daemon
    release.set()
    calls[0].join(1)
    controller.stop()
    run_thread.join(1)
    assert not run_thread.is_alive()

    controller_without_link = TrayController(lambda: None, lambda: None)
    no_link_thread = threading.Thread(target=controller_without_link.run)
    no_link_thread.start()
    deadline = time.monotonic() + 1
    while controller_without_link._icon is None and time.monotonic() < deadline:
        time.sleep(0.005)
    assert all(item.text != "Mit diesem Browser verbinden" for item in controller_without_link._icon.menu.items
               if isinstance(item, FakeMenuItem))
    controller_without_link.stop()
    no_link_thread.join(1)
    assert not no_link_thread.is_alive()


def test_shutdown_does_not_wait_for_running_presence_request(tmp_path):
    token_started = threading.Event()
    token_release = threading.Event()
    harness = Harness(tmp_path)

    def blocking_token(_api):
        token_started.set()
        token_release.wait(2)
        return "late-token"

    harness.deps.presence_token_fn = blocking_token
    harness.start()
    assert token_started.wait(1)
    started = time.monotonic()
    harness.stop()
    assert time.monotonic() - started < 1
    token_release.set()
    deadline = time.monotonic() + 1
    while any(thread.name == "marathon-client-presence" and thread.is_alive()
              for thread in threading.enumerate()) and time.monotonic() < deadline:
        time.sleep(0.005)
    assert not any(thread.name == "marathon-client-presence" and thread.is_alive()
                   for thread in threading.enumerate())
    assert harness.presence_fn() is None



def test_bridge_creation_and_start_errors_do_not_block_worker(tmp_path, caplog):
    cases = (
        (Harness(tmp_path, bridge_factory_error=RuntimeError("factory failed")), "Loopback-Bridge konnte nicht erstellt werden"),
        (Harness(tmp_path, bridge_start_error=RuntimeError("start failed")), "Loopback-Bridge konnte nicht gestartet werden"),
    )
    for harness, message in cases:
        with caplog.at_level(logging.ERROR, logger="marathon.client.app"):
            harness.start()
        assert harness.runtime.started.is_set()
        assert message in caplog.text
        harness.stop()
