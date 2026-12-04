"""Tests for the Windows production tray lifecycle."""

# IMPORTS
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import run
from marathon.prod import tray


# STATIC
class FakeMenuItem:
    def __init__(self, text, action=None, **kwargs):
        self.text = text
        self.action = action
        self.enabled = kwargs.get("enabled", True)

    def label(self):
        return self.text(self) if callable(self.text) else self.text


class FakeMenu(list):
    SEPARATOR = object()

    def __init__(self, *items):
        super().__init__(items)


class FakeIcon:
    def __init__(self, _name, image, _title, menu):
        self.image = image
        self.menu = menu
        self.stopped = threading.Event()
        self.updated = threading.Event()
        self.status_history = [self.menu[0].label()]

    def run(self):
        self.stopped.wait(2)

    def stop(self):
        self.stopped.set()

    def update_menu(self):
        self.status_history.append(self.menu[0].label())
        self.updated.set()

    def item(self, name):
        return next(
            item for item in self.menu
            if isinstance(item, FakeMenuItem)
            and (item.label() == name or (name == "Status: " and item.label().startswith(name)))
        )


class FakePystray:
    Menu = FakeMenu
    MenuItem = FakeMenuItem

    def __init__(self):
        self.icons = []

    def Icon(self, *args):
        icon = FakeIcon(*args)
        self.icons.append(icon)
        return icon


class Harness:
    def __init__(self, tmp_path, monkeypatch, *, mutex=True, health=None, run_code=None):
        self.pystray = FakePystray()
        self.messages = []
        self.health = health or (lambda _url, _timeout: 200)
        self.run_code_impl = run_code or (lambda _command, _timeout: "code output")
        self.config = SimpleNamespace(
            server=SimpleNamespace(host="0.0.0.0", port=8123),
            proxy=SimpleNamespace(public_url="https://marathon.example.test"),
        )
        self.data = tmp_path / ".data"
        self.root = tmp_path
        self.data.mkdir()
        monkeypatch.setattr(tray, "load_server_config", lambda: self.config)
        monkeypatch.setattr(tray, "data_dir", self.data)
        self.deps = tray.TrayDeps(
            pystray=self.pystray,
            load_image=lambda _path: object(),
            message_box=lambda title, text: self.messages.append((title, text)),
            http_get=self.health,
            open_url=lambda _url: None,
            open_file=lambda _path: None,
            acquire_mutex=lambda _name: mutex,
            hide_console=lambda: None,
            run_code=self.run_code_impl,
        )

    def start(self, serve, *, code_command=None, set_child_output=None):
        self.result = []
        thread = threading.Thread(
            target=lambda: self.result.append(
                tray.run_tray(
                    serve=serve,
                    code_command=code_command or (lambda command: [command]),
                    root=self.root,
                    set_child_output=set_child_output or run.set_child_output,
                    deps=self.deps,
                )
            ),
            daemon=True,
        )
        thread.start()
        self.thread = thread
        return thread

    def icon(self):
        deadline = time.monotonic() + 1
        while not self.pystray.icons and time.monotonic() < deadline:
            time.sleep(0.005)
        assert self.pystray.icons
        return self.pystray.icons[0]

    def status(self):
        return self.icon().item("Status: ").label()


def wait_for(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_busy_mutex_shows_message_before_returning_zero(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch, mutex=False)
    calls = []
    message_entered = threading.Event()
    release_message = threading.Event()
    harness.deps.message_box = lambda title, text: (
        harness.messages.append((title, text)),
        message_entered.set(),
        release_message.wait(1),
    )
    result = []
    worker = threading.Thread(
        target=lambda: result.append(
            tray.run_tray(
                serve=lambda *_args: calls.append("serve") or 0,
                code_command=lambda command: [command],
                root=tmp_path,
                set_child_output=run.set_child_output,
                deps=harness.deps,
            )
        ),
        daemon=True,
    )
    worker.start()

    assert message_entered.wait(0.5)
    assert worker.is_alive()
    assert harness.messages == [("Marathon", "Marathon-Server läuft bereits")]
    release_message.set()
    worker.join(timeout=0.5)
    assert not worker.is_alive()
    assert result == [0]
    assert calls == []


def test_status_changes_only_after_first_successful_health_response(tmp_path, monkeypatch):
    first_failure = threading.Event()
    second_request = threading.Event()
    release_success = threading.Event()
    call_count = 0

    def health(_url, _timeout):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            first_failure.set()
            return 503
        if call_count == 2:
            second_request.set()
            release_success.wait(1)
            return 200
        return 503

    harness = Harness(tmp_path, monkeypatch, health=health)
    monkeypatch.setattr(tray, "HEALTH_INTERVAL_S", 0.01)
    harness.start(lambda stop_event, *_args: stop_event.wait(1) or 0)

    icon = harness.icon()
    assert first_failure.wait(0.5)
    assert harness.status() == "Status: Startet …"
    assert second_request.wait(0.5)
    assert harness.status() == "Status: Startet …"
    release_success.set()
    assert wait_for(lambda: "Status: Läuft" in icon.status_history)
    assert wait_for(lambda: "Status: Nicht erreichbar" in icon.status_history)
    assert icon.status_history[0] == "Status: Startet …"
    harness.icon().item("Beenden").action(harness.icon(), None)
    assert wait_for(lambda: not harness.thread.is_alive())


def test_blocked_health_check_does_not_block_menu_or_shutdown(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def blocked_health(_url, _timeout):
        entered.set()
        release.wait(1)
        return 200

    harness = Harness(tmp_path, monkeypatch, health=blocked_health)
    stopped = threading.Event()

    def serve(stop_event, _restart_event):
        stop_event.wait(1)
        stopped.set()
        return 0

    harness.start(serve)
    icon = harness.icon()

    assert entered.wait(0.5)
    started = time.monotonic()
    icon.item("Beenden").action(icon, None)
    assert time.monotonic() - started < 0.1
    assert wait_for(lambda: not harness.thread.is_alive(), timeout=0.5)
    assert stopped.is_set()
    release.set()


def test_stop_waits_for_serve_then_stops_icon(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch)
    serving = threading.Event()
    release = threading.Event()

    def serve(stop_event, _restart_event):
        serving.set()
        stop_event.wait(1)
        release.wait(1)
        return 0

    harness.start(serve)
    icon = harness.icon()
    assert serving.wait(0.5)
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: harness.status() == "Status: Wird beendet …")
    assert not icon.stopped.is_set()
    release.set()
    assert wait_for(lambda: icon.stopped.is_set())
    assert wait_for(lambda: not harness.thread.is_alive())


def test_unresponsive_serve_is_bounded_and_logged(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch)
    monkeypatch.setattr(tray, "SERVER_STOP_TIMEOUT_S", 0.02)
    harness.start(lambda *_args: threading.Event().wait() or 0)
    icon = harness.icon()
    icon.item("Beenden").action(icon, None)

    assert wait_for(lambda: not harness.thread.is_alive(), timeout=0.5)
    assert "Server und Datenbank nach 180 s nicht beendet" in (harness.data / "run.log").read_text(encoding="utf-8")
    assert icon.stopped.is_set()


def test_serve_ending_by_itself_keeps_tray_with_finished_status(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch)
    harness.start(lambda *_args: 0)
    icon = harness.icon()

    assert wait_for(lambda: harness.status() == "Status: Beendet – siehe Log")
    assert not icon.stopped.is_set()
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: not harness.thread.is_alive())


def test_code_output_is_shown_in_message_not_log(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch, run_code=lambda command, timeout: "secret generated code")
    monkeypatch.setattr(tray, "SERVER_STOP_TIMEOUT_S", 0.02)
    harness.start(lambda stop_event, *_args: stop_event.wait(1) or 0, code_command=lambda command: ["python", command])
    icon = harness.icon()
    icon.item("Admin-Code anzeigen").action(icon, None)

    assert wait_for(lambda: ("Marathon", "secret generated code") in harness.messages)
    log_text = (harness.data / "run.log").read_text(encoding="utf-8")
    assert "secret generated code" not in log_text
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: not harness.thread.is_alive())


def test_code_timeout_shows_error_message(tmp_path, monkeypatch):
    def timeout(_command, _timeout):
        raise subprocess.TimeoutExpired("code", 60)

    harness = Harness(tmp_path, monkeypatch, run_code=timeout)
    monkeypatch.setattr(tray, "SERVER_STOP_TIMEOUT_S", 0.02)
    harness.start(lambda stop_event, *_args: stop_event.wait(1) or 0)
    icon = harness.icon()
    icon.item("Test-Dummy-Code anzeigen").action(icon, None)
    assert wait_for(lambda: any(text == "Code konnte nicht erzeugt werden – siehe Log" for _, text in harness.messages))
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: not harness.thread.is_alive())


def test_log_is_rotated_and_child_output_is_redirected(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch)
    log = harness.data / "run.log"
    log.write_text("previous\n", encoding="utf-8")
    previous_child_output = run.child_output
    seen = []
    setter_calls = []

    def set_output(stream):
        setter_calls.append(stream)
        run.set_child_output(stream)

    def serve(*_args):
        seen.append((run.child_output, run.sys.stdout, run.sys.stderr))
        return 0

    harness.start(serve, set_child_output=set_output)
    icon = harness.icon()
    assert wait_for(lambda: harness.status() == "Status: Beendet – siehe Log")
    assert seen and seen[0][0] is seen[0][1] is seen[0][2]
    assert (harness.data / "run.log.1").read_text(encoding="utf-8") == "previous\n"
    assert log.exists()
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: not harness.thread.is_alive())
    assert len(setter_calls) == 2 and setter_calls[0] is seen[0][0] and setter_calls[1] is None
    assert run.child_output is previous_child_output


def test_config_exception_is_logged_when_console_stderr_is_none(tmp_path, monkeypatch):
    harness = Harness(tmp_path, monkeypatch)

    def fail_config():
        raise RuntimeError("config load failure")

    monkeypatch.setattr(tray, "load_server_config", fail_config)
    monkeypatch.setattr(tray.sys, "stderr", None)

    result = tray.run_tray(
        serve=lambda *_args: 0,
        code_command=lambda command: [command],
        root=tmp_path,
        set_child_output=run.set_child_output,
        deps=harness.deps,
    )

    assert result == 1
    log_text = (harness.data / "run.log").read_text(encoding="utf-8")
    assert "Traceback (most recent call last)" in log_text
    assert "RuntimeError: config load failure" in log_text
    assert tray.sys.stderr is None


def test_run_py_rejects_tray_on_non_windows(monkeypatch, capsys):
    monkeypatch.setattr(run, "is_windows", False)
    assert run.main(["--tray"]) == 2
    assert "--tray gibt es nur unter Windows" in capsys.readouterr().err


def test_windows_tray_routing_loads_optional_dependencies_first(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "is_windows", True)
    monkeypatch.setattr(run, "root_dir", tmp_path)
    monkeypatch.setattr(run, "venv_python", lambda: tmp_path / ".tools" / "python" / "python.exe")
    monkeypatch.setattr(run.sys, "path", list(run.sys.path))
    calls = []
    monkeypatch.setattr(
        tray,
        "run_tray",
        lambda **kwargs: calls.append(kwargs) or 7,
    )

    assert run.main(["--tray"]) == 7
    assert run.sys.path[0] == str(tmp_path / ".tools" / "tray")
    assert calls[0]["serve"] is run.serve
    assert calls[0]["root"] == tmp_path
    assert calls[0]["set_child_output"] is run.set_child_output
    assert calls[0]["code_command"]("admin-code") == [
        str(tmp_path / ".tools" / "python" / "python.exe"),
        "-m",
        "marathon.server.auth",
        "admin-code",
    ]


def test_tray_rejects_combined_modes(monkeypatch):
    monkeypatch.setattr(run, "is_windows", True)
    for extra_args in (["--dev"], ["--trust"], ["admin-code"], ["mail-test", "person@example.test"]):
        with pytest.raises(SystemExit) as caught:
            run.main(["--tray", *extra_args])
        assert caught.value.code == 2


def test_child_output_is_used_for_child_processes(monkeypatch):
    output = object()
    calls = []
    monkeypatch.setattr(run, "child_output", output)
    monkeypatch.setattr(run.subprocess, "Popen", lambda command, **kwargs: calls.append(kwargs) or object())
    run._start_child(["child"])
    assert calls[-1]["stdout"] is output
    assert calls[-1]["stderr"] == run.subprocess.STDOUT

    monkeypatch.setattr(run.subprocess, "run", lambda command, **kwargs: calls.append(kwargs) or SimpleNamespace(returncode=0))
    run._run_command(["child"], timeout=1)
    assert calls[-1]["stdout"] is output
    assert calls[-1]["stderr"] == run.subprocess.STDOUT

    class FinishedProcess:
        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(run.subprocess, "Popen", lambda command, **kwargs: calls.append(kwargs) or FinishedProcess())
    assert run._run_updater(threading.Event(), timeout_s=1) == 0
    assert calls[-1]["stdout"] is output
    assert calls[-1]["stderr"] == run.subprocess.STDOUT


@pytest.mark.parametrize("blocked_stage", ["code", "message"])
def test_blocked_code_or_message_does_not_block_shutdown(tmp_path, monkeypatch, blocked_stage):
    entered = threading.Event()
    release = threading.Event()

    def blocked_code(_command, _timeout):
        entered.set()
        release.wait(2)
        return "generated code"

    harness = Harness(tmp_path, monkeypatch, run_code=blocked_code if blocked_stage == "code" else None)
    if blocked_stage == "message":
        harness.deps.message_box = lambda *_args: (entered.set(), release.wait(2))
    monkeypatch.setattr(tray, "SERVER_STOP_TIMEOUT_S", 0.05)
    harness.start(lambda stop_event, *_args: stop_event.wait(1) or 0)
    icon = harness.icon()

    icon.item("Admin-Code anzeigen").action(icon, None)
    assert entered.wait(0.5)
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: not harness.thread.is_alive(), timeout=0.5)
    release.set()


def test_mutex_and_hidden_console_precede_server_child(tmp_path, monkeypatch):
    events = []
    harness = Harness(tmp_path, monkeypatch)
    harness.deps.acquire_mutex = lambda _name: events.append("mutex") or True
    harness.deps.hide_console = lambda: events.append("hidden")
    harness.start(lambda *_args: events.append("child") or 0)

    assert wait_for(lambda: harness.status() == "Status: Beendet – siehe Log")
    assert events == ["mutex", "hidden", "child"]
    icon = harness.icon()
    icon.item("Beenden").action(icon, None)
    assert wait_for(lambda: not harness.thread.is_alive())
