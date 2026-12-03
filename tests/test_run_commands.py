"""Tests for runner console and emergency commands."""

# IMPORTS
import io
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import build
import run
from run_helpers import FakeProcess, completed, ready_runner



def test_finite_command_timeout_becomes_build_error(monkeypatch):
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(run.subprocess, "run", timeout)

    with pytest.raises(build.BuildError, match="named-command"):
        run._run_command(["named-command"], timeout=3)


def watch_stream(stream):
    stop_event = threading.Event()
    thread = run._watch_console(stop_event, stream)
    thread.join(timeout=1)
    assert not thread.is_alive()
    return stop_event


class WaitingJobProcess:
    def __init__(self):
        self.args = []
        self.returncode = None
        self.waiting = threading.Event()
        self.release = threading.Event()
        self.terminated = threading.Event()
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.waiting.set()
        if not self.release.wait(timeout):
            raise subprocess.TimeoutExpired(self.args, timeout)
        return self.returncode

    def terminate(self):
        self.returncode = -15
        self.terminated.set()
        self.release.set()

    def kill(self):
        self.killed = True
        self.returncode = -9
        self.release.set()


class StopAfterStartStream:
    def __init__(self, ready):
        self.ready = ready
        self.calls = 0

    def readline(self):
        self.calls += 1
        if self.calls == 1:
            return "test-dummy-code\n"
        if self.calls == 2:
            assert self.ready.wait(1)
            return "stop\n"
        return ""


def test_test_dummy_code_console_job_is_asynchronous(monkeypatch):
    process = WaitingJobProcess()
    started = threading.Event()
    commands = []

    def fake_popen(command, **kwargs):
        commands.append(command)
        started.set()
        return process

    monkeypatch.setattr(run, "venv_python", lambda: Path("python"))
    monkeypatch.setattr(run.subprocess, "Popen", fake_popen)
    stop_event = threading.Event()
    watcher = run._watch_console(stop_event, io.StringIO("TEST-DUMMY-CODE\n"))
    try:
        assert started.wait(1)
        assert process.waiting.wait(1)
        watcher.join(timeout=1)
        assert not watcher.is_alive()
        assert process.returncode is None
        assert commands == [["python", "-m", "marathon.server.auth", "test-dummy-code"]]
    finally:
        process.returncode = 0
        process.release.set()
        watcher.join(timeout=1)
        for job_thread in stop_event._admin_code_jobs._threads:
            job_thread.join(timeout=1)
            assert not job_thread.is_alive()


def test_test_dummy_code_console_rejects_address_without_process(capsys, monkeypatch):
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("unexpected process"))

    watch_stream(io.StringIO("test-dummy-code x\n"))

    assert "Fehler: test-dummy-code erwartet keine Adresse" in capsys.readouterr().out


def test_test_dummy_code_console_stop_terminates_running_job(monkeypatch):
    process = WaitingJobProcess()
    monkeypatch.setattr(run, "venv_python", lambda: Path("python"))
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: process)
    stop_event = threading.Event()
    watcher = run._watch_console(stop_event, StopAfterStartStream(process.waiting))

    try:
        assert process.waiting.wait(1)
        watcher.join(timeout=1)
        assert not watcher.is_alive()
        assert stop_event.is_set()
        assert process.terminated.wait(1)
        assert process.returncode == -15
    finally:
        process.release.set()
        watcher.join(timeout=1)
        for job_thread in stop_event._admin_code_jobs._threads:
            job_thread.join(timeout=1)


def test_test_dummy_code_console_job_has_timeout(capsys, monkeypatch):
    process = FakeProcess()
    monkeypatch.setattr(run, "venv_python", lambda: Path("python"))
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(run, "console_admin_code_timeout_s", 0.01)
    monkeypatch.setattr(run, "console_admin_code_poll_interval_s", 0.001)
    stop_event = threading.Event()
    run._watch_console(stop_event, io.StringIO("test-dummy-code\n")).join(timeout=1)
    jobs = stop_event._admin_code_jobs
    jobs._threads[0].join(timeout=1)

    assert not jobs._threads[0].is_alive()
    assert process.returncode == -15 or process.killed
    assert "Fehler: test-dummy-code hat nicht rechtzeitig geantwortet" in capsys.readouterr().out


def test_test_dummy_code_invokes_auth_subcommand(monkeypatch):
    calls = []
    monkeypatch.setattr(run, "venv_python", lambda: Path("python"))
    monkeypatch.setattr(
        run,
        "_run_command",
        lambda command, timeout: calls.append((command, timeout)) or SimpleNamespace(returncode=4),
    )

    assert run._test_dummy_code() == 4
    assert calls == [(["python", "-m", "marathon.server.auth", "test-dummy-code"], 60)]


def test_stop_command_requests_stop_once_and_returns_child_exit_code():
    stop_event = watch_stream(io.StringIO("stop\n"))
    process = FakeProcess(returncode=None, signal_returncode=23)

    assert stop_event.is_set()
    assert run._wait_child(process, stop_event) == 23
    assert process.signals == [signal.SIGINT]


def test_stop_command_ignores_case_and_surrounding_whitespace():
    stop_event = watch_stream(io.StringIO(" STOP \n"))
    process = FakeProcess(returncode=None, signal_returncode=0)

    assert stop_event.is_set()
    assert run._wait_child(process, stop_event) == 0
    assert process.signals == [signal.SIGINT]


console_help = """Befehle:
  stop             Server und Datenbank beenden
  restart          Server sauber neu starten; die Datenbank läuft weiter
  admin-code       Einmal-Code für die Admin-Anmeldung ausgeben (15 Minuten gültig)
  test-dummy-code  Einmal-Code für den Test-Dummy ausgeben (15 Minuten gültig)
  help             Diese Übersicht anzeigen
"""


def test_help_console_prints_all_commands(capsys):
    watch_stream(io.StringIO("HeLp\n"))

    assert capsys.readouterr().out == console_help


@pytest.mark.parametrize(("input_line", "expected"), [("  foo  \n", "foo"), ("restart\n", "restart")])
def test_unknown_console_input_suggests_help(input_line, expected, capsys):
    watch_stream(io.StringIO(input_line))

    assert capsys.readouterr().out == (
        f"Unbekannter Befehl: {expected} – „help“ zeigt alle Befehle\n"
    )


def test_start_help_describes_console_help(capsys):
    with pytest.raises(SystemExit) as error:
        run.main(["--help"])

    assert error.value.code == 0
    assert "Während des Betriebs: help und Enter zeigt alle Konsolenbefehle." in capsys.readouterr().out


def test_empty_console_line_is_ignored(capsys):
    watch_stream(io.StringIO("\n"))

    assert capsys.readouterr().out == ""


def test_other_console_input_is_ignored():
    stop_event = watch_stream(io.StringIO("exit\nstop now\n"))
    process = FakeProcess(returncode=6)

    assert not stop_event.is_set()
    assert run._wait_child(process, stop_event) == 6
    assert process.signals == []


def test_eof_does_not_stop_child_and_finished_process_ends_waiting():
    stop_event = watch_stream(io.StringIO(""))
    process = FakeProcess(returncode=8)

    assert not stop_event.is_set()
    assert run._wait_child(process, stop_event) == 8
    assert process.signals == []


def test_unresponsive_child_is_killed_after_grace_period():
    stop_event = threading.Event()
    stop_event.set()
    process = FakeProcess()

    assert run._wait_child(process, stop_event, grace_s=0.01) == -9
    assert process.signals == [signal.SIGINT]
    assert process.killed
    assert 0 < process.wait_timeouts[-1] <= 5


def test_keyboard_interrupt_requests_orderly_stop():
    process = FakeProcess(signal_returncode=0, interrupt_on_wait=True)

    assert run._wait_child(process, threading.Event()) == 0
    assert process.signals == [signal.SIGINT]


def test_start_server_stops_child_if_interrupted_before_wait(monkeypatch):
    process = FakeProcess(signal_returncode=0)
    starts = []

    def watch_console(stop_event, restart_event=None):
        restart_event.set()

    monkeypatch.setattr(run, "_watch_console", watch_console)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: starts.append(args[0]) or process)
    monkeypatch.setattr(run, "_wait_child", lambda *args, **kwargs: (_ for _ in ()).throw(KeyboardInterrupt))

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 1
    assert process.signals == [signal.SIGINT]


@pytest.mark.parametrize("ended", ["server", "vite"])
def test_dev_child_exit_stops_the_other_child(ready_runner, monkeypatch, capsys, ended):
    server = FakeProcess(args=("python", "-m", "marathon.server"), signal_returncode=0)
    vite = FakeProcess(args=("vite",))
    if ended == "server":
        server.returncode = 7
        expected_code = 7
    else:
        vite.returncode = 7
        expected_code = 7

    def fake_start_child(command, **kwargs):
        return server if command[-1:] == ["marathon.server"] else vite

    monkeypatch.setattr(run, "_start_child", fake_start_child)
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)
    monkeypatch.setattr(run, "node_env", lambda: {})
    monkeypatch.setattr(run, "ui_command", lambda *args: ["vite"])

    assert run.start_dev(ready_runner, Path("python")) == expected_code
    assert server.returncode is not None
    assert vite.returncode is not None
    assert "Beenden mit „stop“, Neustart mit „restart“ und Enter" in capsys.readouterr().out
    assert server.signals == ([] if ended == "server" else [signal.SIGINT])


@pytest.mark.skipif(os.name != "posix", reason="POSIX signal handling required")
def test_stop_command_stops_real_signal_aware_child_under_two_seconds():
    import select

    script = "import signal, time; signal.signal(signal.SIGINT, lambda *_: exit(0)); print('ready', flush=True); time.sleep(10)"
    process = run._start_child([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    assert select.select([process.stdout], [], [], 1)[0]
    assert process.stdout.readline().strip() == "ready"
    stop_event = threading.Event()
    watcher = run._watch_console(stop_event, io.StringIO("stop\n"))
    started = time.monotonic()
    try:
        assert run._wait_child(process, stop_event, grace_s=1) == 0
    finally:
        watcher.join(timeout=0.2)
        if process.poll() is None:
            process.kill()
            process.wait(timeout=1)
    assert time.monotonic() - started < 2


def test_stop_and_keyboard_interrupt_request_stop_at_most_once():
    stop_event = threading.Event()
    stop_event.set()
    process = FakeProcess(interrupt_on_wait=True)

    assert run._wait_child(process, stop_event, grace_s=0.01) == -9
    assert process.signals == [signal.SIGINT]


@pytest.mark.skipif(os.name != "posix", reason="POSIX process sessions required")
def test_start_child_creates_posix_session(monkeypatch):
    captured = {}

    def fake_popen(command, **kwargs):
        captured.update(kwargs)
        return "child"

    monkeypatch.setattr(run.subprocess, "Popen", fake_popen)

    assert run._start_child(["server"]) == "child"
    assert captured["stdin"] == subprocess.DEVNULL
    assert captured["start_new_session"] is True


def test_start_child_disables_stdin_and_creates_windows_process_group(monkeypatch):
    captured = {}
    group_flag = 512

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return "child"

    monkeypatch.setattr(run.os, "name", "nt")
    monkeypatch.setattr(run.subprocess, "CREATE_NEW_PROCESS_GROUP", group_flag, raising=False)
    monkeypatch.setattr(run.subprocess, "Popen", fake_popen)

    assert run._start_child(["server"], stdin=subprocess.PIPE) == "child"
    assert captured["stdin"] == subprocess.DEVNULL
    assert captured["creationflags"] == group_flag


def test_request_stop_uses_windows_ctrl_break(monkeypatch):
    expected_signal = 21
    monkeypatch.setattr(run.os, "name", "nt")
    monkeypatch.setattr(run.signal, "CTRL_BREAK_EVENT", expected_signal, raising=False)
    process = FakeProcess()

    run._request_stop(process)

    assert process.signals == [expected_signal]


def test_request_stop_ignores_os_error_only_after_child_exit():
    class VanishedProcess(FakeProcess):
        def send_signal(self, sig):
            raise OSError("child already exited")

    run._request_stop(VanishedProcess(returncode=0))
    with pytest.raises(OSError, match="child already exited"):
        run._request_stop(VanishedProcess())


def test_dev_keyboard_interrupt_stops_both_children(ready_runner, monkeypatch):
    server = FakeProcess(args=("python", "-m", "marathon.server"), signal_returncode=0)
    vite = FakeProcess(args=("vite",))
    monkeypatch.setattr(run, "_start_child", lambda command, **kwargs: server if command[-1:] == ["marathon.server"] else vite)
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)
    monkeypatch.setattr(run, "node_env", lambda: {})
    monkeypatch.setattr(run, "ui_command", lambda *args: ["vite"])
    monkeypatch.setattr(run, "_wait_for_dev_end", lambda *args: (_ for _ in ()).throw(KeyboardInterrupt))

    assert run.start_dev(ready_runner, Path("python")) == 0
    assert server.signals == [signal.SIGINT]
    assert vite.returncode == -15


class AdminCodeProcess:
    def __init__(self, wait_action=None):
        self.wait_action = wait_action
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.wait_action is not None:
            return self.wait_action(self, timeout)
        self.returncode = 0
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9


def test_console_admin_code_runs_command_and_inherits_output(monkeypatch, capsys):
    process = AdminCodeProcess()
    commands = []

    def fake_popen(command, **kwargs):
        commands.append((command, kwargs))
        print("admin stdout")
        print("admin stderr", file=sys.stderr)
        return process

    monkeypatch.setattr(run.subprocess, "Popen", fake_popen)
    stop_event = threading.Event()
    thread = run._watch_console(stop_event, io.StringIO("admin-code\n"))
    thread.join(timeout=1)
    jobs = getattr(stop_event, "_admin_code_jobs")
    assert jobs._threads[0].daemon is True
    jobs._threads[0].join(timeout=1)

    assert commands[0][0] == [
        str(run.venv_python()), "-m", "marathon.server.auth", "admin-code"
    ]
    assert "stdout" not in commands[0][1]
    assert "stderr" not in commands[0][1]
    captured = capsys.readouterr()
    assert "admin stdout" in captured.out
    assert "admin stderr" in captured.err


def test_console_admin_code_with_address_prints_error(monkeypatch, capsys):
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("no process expected"))
    stop_event = threading.Event()
    thread = run._watch_console(stop_event, io.StringIO("admin-code a@b.de\n"))
    thread.join(timeout=1)

    assert "Fehler: admin-code erwartet keine Adresse" in capsys.readouterr().out


def test_console_admin_code_timeout_keeps_accepting_stop(monkeypatch, capsys):
    timed_out = threading.Event()
    process = AdminCodeProcess()

    def never_finishes(child, timeout):
        raise subprocess.TimeoutExpired("admin-code", timeout)

    process.wait_action = never_finishes
    process.kill = lambda: (setattr(process, "killed", True), timed_out.set(), setattr(process, "returncode", -9))
    monkeypatch.setattr(run, "console_admin_code_timeout_s", 0.01, raising=False)
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: process)

    class TimeoutThenStop:
        def __init__(self):
            self.lines = iter(("admin-code\n", "stop\n"))

        def readline(self):
            line = next(self.lines, "")
            if line and line.startswith("stop") and not timed_out.wait(timeout=1):
                return ""
            return line

    stop_event = threading.Event()
    thread = run._watch_console(stop_event, TimeoutThenStop())
    thread.join(timeout=2)
    jobs = getattr(stop_event, "_admin_code_jobs")
    jobs._threads[0].join(timeout=1)

    assert not thread.is_alive()
    assert stop_event.is_set()
    assert "Fehler: admin-code hat nicht rechtzeitig geantwortet" in capsys.readouterr().out


def test_stop_during_admin_code_terminates_process(monkeypatch):
    started = threading.Event()
    process = AdminCodeProcess(wait_action=lambda child, timeout: (_ for _ in ()).throw(
        subprocess.TimeoutExpired("admin-code", timeout)
    ))

    def fake_popen(*args, **kwargs):
        started.set()
        return process

    monkeypatch.setattr(run.subprocess, "Popen", fake_popen)

    class AdminThenStop:
        def __init__(self):
            self.lines = iter(("admin-code\n", "stop\n"))

        def readline(self):
            line = next(self.lines, "")
            if line and line.startswith("stop") and not started.wait(timeout=1):
                return ""
            return line

    stop_event = threading.Event()
    thread = run._watch_console(stop_event, AdminThenStop())
    thread.join(timeout=1)

    assert not thread.is_alive()
    assert stop_event.is_set()
    jobs = getattr(stop_event, "_admin_code_jobs")
    jobs._threads[0].join(timeout=1)
    assert process.terminated


def test_restart_does_not_wait_for_admin_code(monkeypatch):
    started = threading.Event()
    process = AdminCodeProcess(wait_action=lambda child, timeout: (_ for _ in ()).throw(
        subprocess.TimeoutExpired("admin-code", timeout)
    ))

    def fake_popen(*args, **kwargs):
        started.set()
        return process

    monkeypatch.setattr(run.subprocess, "Popen", fake_popen)
    stop_event = threading.Event()
    restart_event = threading.Event()
    thread = run._watch_console(
        stop_event, io.StringIO("admin-code\nrestart\n"), restart_event
    )
    thread.join(timeout=1)

    assert not thread.is_alive()
    assert restart_event.is_set()
    assert started.wait(timeout=1)
    jobs = getattr(stop_event, "_admin_code_jobs")
    jobs.cancel()
    jobs._threads[0].join(timeout=1)
    assert process.terminated
