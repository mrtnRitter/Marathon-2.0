"""Tests for terminal-free service startup and lifecycle signals."""

# IMPORTS
import io
import signal
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import run
from run_helpers import FakeProcess, ready_runner


# FUNC
def test_console_attached_requires_a_working_tty(monkeypatch):
    class Tty:
        def isatty(self):
            return True

    class NotTty:
        def isatty(self):
            return False

    class BrokenTty:
        def isatty(self):
            raise OSError("closed")

    assert run.console_attached(None) is False
    monkeypatch.setattr(run.sys, "stdin", Tty())
    assert run.console_attached() is True
    assert run.console_attached(NotTty()) is False
    assert run.console_attached(BrokenTty()) is False
    assert run.console_attached(Tty()) is True
    assert run.console_attached(io.StringIO()) is False


def test_start_server_without_tty_has_no_console_thread_or_hint(monkeypatch, capsys):
    monkeypatch.setattr(run, "console_attached", lambda: False)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: pytest.fail("console watcher started"))
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: FakeProcess(returncode=0))
    monkeypatch.setattr(run, "_wait_child", lambda *args, **kwargs: 0)

    assert run.start_server(Path("python")) == 0
    assert "Beenden mit" not in capsys.readouterr().out


def test_start_dev_without_tty_has_no_console_thread_or_hint(ready_runner, monkeypatch, capsys):
    monkeypatch.setattr(run, "console_attached", lambda: False)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: pytest.fail("console watcher started"))
    monkeypatch.setattr(run, "_start_child", lambda command, **kwargs: FakeProcess(args=command, returncode=0))
    monkeypatch.setattr(run, "_wait_for_dev_end", lambda *args, **kwargs: (0, "server"))

    assert run.start_dev(ready_runner, Path("python")) == 0
    assert "Beenden mit" not in capsys.readouterr().out


def _prepare_main(monkeypatch, ready_runner):
    monkeypatch.setattr(run, "_validate_prerequisites", lambda dev: None)
    monkeypatch.setattr(run, "load_server_config", lambda: ready_runner)
    events = []
    monkeypatch.setattr(run, "start_database", lambda config: events.append("database-start") or True)
    monkeypatch.setattr(run, "_run_database_command", lambda venv, command: events.append(command))
    monkeypatch.setattr(run, "stop_database", lambda: events.append("database-stop"))
    return events


def _capture_signal_handlers(monkeypatch):
    handlers = {}

    def set_handler(signum, handler):
        handlers.setdefault(signum, signal.SIG_DFL)
        if handler is not signal.SIG_DFL:
            handlers[signum] = handler
        return signal.SIG_DFL

    monkeypatch.setattr(run.signal, "signal", set_handler)
    return handlers


def test_sighup_restarts_server_without_stopping_database(ready_runner, monkeypatch):
    events = _prepare_main(monkeypatch, ready_runner)
    handlers = _capture_signal_handlers(monkeypatch)
    monkeypatch.setattr(run, "console_attached", lambda: False)
    processes = [FakeProcess(returncode=0), FakeProcess(returncode=0)]
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("server-start") or processes.pop(0))
    wait_count = 0

    def wait_child(process, stop_event, restart_event=None):
        nonlocal wait_count
        wait_count += 1
        if wait_count == 1:
            handlers[signal.SIGHUP](signal.SIGHUP, None)
        return 0

    monkeypatch.setattr(run, "_wait_child", wait_child)

    assert run.main([]) == 0
    assert events == ["database-start", "upgrade", "server-start", "server-start", "database-stop"]


def test_sighup_during_update_does_not_extend_update(ready_runner, monkeypatch):
    events = _prepare_main(monkeypatch, ready_runner)
    handlers = _capture_signal_handlers(monkeypatch)
    monkeypatch.setattr(run, "console_attached", lambda: False)
    processes = [FakeProcess(returncode=76), FakeProcess(returncode=0)]
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("server-start") or processes.pop(0))
    wait_count = 0

    def wait_child(process, stop_event, restart_event=None):
        nonlocal wait_count
        wait_count += 1
        return 76 if wait_count == 1 else 0

    def run_updater(stop_event, timeout_s):
        handlers[signal.SIGHUP](signal.SIGHUP, None)
        events.append("update")
        return 0

    monkeypatch.setattr(run, "_wait_child", wait_child)
    monkeypatch.setattr(run, "_run_updater", run_updater)

    assert run.main([]) == 0
    assert events == ["database-start", "upgrade", "server-start", "update", "server-start", "database-stop"]


def test_sighup_after_stop_does_not_restart(ready_runner, monkeypatch):
    events = _prepare_main(monkeypatch, ready_runner)
    handlers = _capture_signal_handlers(monkeypatch)
    monkeypatch.setattr(run, "console_attached", lambda: False)
    processes = [FakeProcess(returncode=0)]
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("server-start") or processes.pop(0))

    def wait_child(process, stop_event, restart_event=None):
        stop_event.set()
        handlers[signal.SIGHUP](signal.SIGHUP, None)
        assert not restart_event.is_set()
        return 0

    monkeypatch.setattr(run, "_wait_child", wait_child)

    assert run.main([]) == 0
    assert events == ["database-start", "upgrade", "server-start", "database-stop"]


def test_sigterm_handler_raises_keyboard_interrupt(ready_runner, monkeypatch):
    _prepare_main(monkeypatch, ready_runner)
    handlers = _capture_signal_handlers(monkeypatch)
    monkeypatch.setattr(run, "console_attached", lambda: False)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: FakeProcess(returncode=0))
    monkeypatch.setattr(run, "_wait_child", lambda *args, **kwargs: 0)

    assert run.main([]) == 0
    with pytest.raises(KeyboardInterrupt):
        handlers[signal.SIGTERM](signal.SIGTERM, None)


def test_serve_stops_database_with_pre_set_stop_event_in_worker_thread(monkeypatch):
    stop_event = threading.Event()
    stop_event.set()
    events = []
    monkeypatch.setattr(run, "_validate_prerequisites", lambda dev: None)
    config = SimpleNamespace()
    monkeypatch.setattr(run, "load_server_config", lambda: config)
    monkeypatch.setattr(run, "venv_python", lambda: Path("python"))
    monkeypatch.setattr(run, "start_database", lambda value: events.append("database-start") or True)
    monkeypatch.setattr(run, "_run_database_command", lambda venv, command: events.append("upgrade"))
    monkeypatch.setattr(run, "stop_database", lambda: events.append("database-stop"))
    monkeypatch.setattr(run, "console_attached", lambda: False)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: FakeProcess(signal_returncode=0))
    result = []
    thread = threading.Thread(target=lambda: result.append(run.serve(stop_event=stop_event)))

    thread.start()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert result == [0]
    assert events == ["database-start", "upgrade", "database-stop"]


def test_stop_kills_server_that_ignores_graceful_shutdown(monkeypatch):
    stop_event = threading.Event()

    class StopsOnlyAfterKill(FakeProcess):
        def wait(self, timeout=None):
            self.wait_timeouts.append(timeout)
            if self.killed:
                self.returncode = -9
                return self.returncode
            raise run.subprocess.TimeoutExpired(self.args, timeout)

    process = StopsOnlyAfterKill()
    monkeypatch.setattr(run, "console_attached", lambda: False)

    def start_child(*args, **kwargs):
        stop_event.set()
        return process

    monkeypatch.setattr(run, "_start_child", start_child)

    assert run.start_server(Path("python"), stop_event=stop_event) == -9
    assert process.signals == [signal.SIGINT]
    assert process.killed
    assert process.wait_timeouts == [10.0, 5.0]


@pytest.mark.parametrize("stop_source", ["console", "tray", "sigint"])
def test_serve_returns_zero_for_requested_stops(stop_source, monkeypatch):
    stop_event = threading.Event()
    if stop_source != "sigint":
        stop_event.set()
    events = []
    process = FakeProcess(
        signal_returncode=-2, interrupt_on_wait=stop_source == "sigint"
    )
    monkeypatch.setattr(run, "_validate_prerequisites", lambda dev: None)
    monkeypatch.setattr(run, "load_server_config", lambda: SimpleNamespace())
    monkeypatch.setattr(run, "venv_python", lambda: Path("python"))
    monkeypatch.setattr(
        run, "start_database", lambda config: events.append("database-start") or True
    )
    monkeypatch.setattr(run, "_run_database_command", lambda venv, command: None)
    monkeypatch.setattr(run, "stop_database", lambda: events.append("database-stop"))
    monkeypatch.setattr(run, "console_attached", lambda: False)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: process)

    assert run.serve(stop_event=stop_event) == 0
    assert process.signals == [signal.SIGINT]
    assert events == ["database-start", "database-stop"]
