"""Tests for runner integration of backup restoration."""

# IMPORTS
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import run


# TESTS
def test_start_server_restores_upgrades_and_restarts(monkeypatch, capsys):
    events = []
    processes = [SimpleNamespace(returncode=77), SimpleNamespace(returncode=0)]

    monkeypatch.setattr(run, "console_attached", lambda: True)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: None)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("start") or processes.pop(0))
    monkeypatch.setattr(run, "_wait_child", lambda process, *args, **kwargs: process.returncode)
    monkeypatch.setattr(run, "_run_restore", lambda stop_event, **kwargs: events.append("restore") or 0)
    monkeypatch.setattr(run, "_run_database_command", lambda venv, operation: events.append(operation))

    assert run.start_server(Path("python"), threading.Event(), threading.Event()) == 0
    assert events == ["start", "restore", "upgrade", "start"]
    assert "Backup wird eingespielt …" in capsys.readouterr().out


def test_start_server_stops_after_stop_during_restore(monkeypatch):
    events = []
    stop_event = threading.Event()
    process = SimpleNamespace(returncode=77)

    monkeypatch.setattr(run, "console_attached", lambda: True)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: None)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("start") or process)
    monkeypatch.setattr(run, "_wait_child", lambda *args, **kwargs: 77)

    def stop_while_restoring(event, **kwargs):
        events.append("restore")
        event.set()
        return 1

    monkeypatch.setattr(run, "_run_restore", stop_while_restoring)
    monkeypatch.setattr(run, "_run_database_command", lambda *args: events.append("upgrade"))

    assert run.start_server(Path("python"), stop_event, threading.Event()) == 0
    assert events == ["start", "restore"]


def test_start_server_stops_after_interrupt_while_restore_waits(monkeypatch):
    events = []
    stop_event = threading.Event()

    class RestoreProcess:
        waits = 0

        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 1:
                raise KeyboardInterrupt
            return 0

    restore_process = RestoreProcess()
    monkeypatch.setattr(run, "console_attached", lambda: True)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: None)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("server") or object())
    monkeypatch.setattr(run, "_wait_child", lambda *args, **kwargs: 77)
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: restore_process)
    monkeypatch.setattr(run, "_run_database_command", lambda *args: events.append("upgrade"))

    assert run.start_server(Path("python"), stop_event, threading.Event()) == 0
    assert stop_event.is_set()
    assert restore_process.waits == 2
    assert events == ["server"]


def test_run_restore_timeout_kills_child_and_reports_error(monkeypatch, capsys):
    class Process:
        killed = False

        def wait(self, timeout=None):
            if self.killed:
                return -9
            raise subprocess.TimeoutExpired("restore", timeout)

        def kill(self):
            self.killed = True

    process = Process()
    launches = []

    def popen(command, **kwargs):
        launches.append((command, kwargs))
        return process

    monkeypatch.setattr(run.subprocess, "Popen", popen)

    assert run._run_restore(threading.Event(), timeout_s=0) == 1
    assert launches[0][0] == [sys.executable, "-m", "marathon.restore"]
    assert launches[0][1]["cwd"] == run.root_dir
    assert process.killed is True
    assert "Fehler: Einspielen überschritt das Zeitlimit" in capsys.readouterr().err


def test_start_dev_restores_and_restarts_server_without_stopping_vite(monkeypatch):
    events = []
    servers = [SimpleNamespace(returncode=77), SimpleNamespace(returncode=0)]
    vite = SimpleNamespace(returncode=None)
    waits = [(77, "server"), (0, "server")]

    monkeypatch.setattr(run, "console_attached", lambda: True)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: None)
    monkeypatch.setattr(run, "_start_child", lambda command, **kwargs: (
        events.append("vite") or vite if any("vite" in str(part) for part in command) else events.append("server") or servers.pop(0)
    ))
    monkeypatch.setattr(run, "_wait_for_dev_end", lambda *args, **kwargs: waits.pop(0))
    monkeypatch.setattr(run, "_run_restore", lambda stop_event, **kwargs: events.append("restore") or 0)
    monkeypatch.setattr(run, "_run_database_command", lambda venv, operation: events.append(operation))
    monkeypatch.setattr(run, "_finish_server", lambda process, name, request_stop=True: events.append(
        "finish-vite" if name == "vite" else "finish-server"
    ))

    assert run.start_dev(SimpleNamespace(host="127.0.0.1", port=8000), Path("python")) == 0
    assert events.count("vite") == 1
    assert events.count("server") == 2
    assert events.index("restore") < events.index("upgrade")
    assert events.count("finish-vite") == 1


def test_start_server_restarts_after_restore_timeout(monkeypatch, capsys):
    events = []
    servers = [SimpleNamespace(returncode=77), SimpleNamespace(returncode=0)]

    class RestoreProcess:
        killed = False

        def wait(self, timeout=None):
            if self.killed:
                return -9
            raise subprocess.TimeoutExpired("restore", timeout)

        def kill(self):
            self.killed = True

    restore_process = RestoreProcess()
    monkeypatch.setattr(run, "restore_timeout_s", 0)
    monkeypatch.setattr(run, "console_attached", lambda: True)
    monkeypatch.setattr(run, "_watch_console", lambda *args, **kwargs: None)
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: events.append("start") or servers.pop(0))
    monkeypatch.setattr(run, "_wait_child", lambda process, *args, **kwargs: process.returncode)
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: restore_process)
    monkeypatch.setattr(run, "_run_database_command", lambda venv, operation: events.append(operation))

    assert run.start_server(Path("python"), threading.Event(), threading.Event()) == 0
    assert restore_process.killed is True
    assert events == ["start", "upgrade", "start"]
    assert "Fehler: Einspielen überschritt das Zeitlimit" in capsys.readouterr().err


def test_run_restore_start_failure_reports_error(monkeypatch, capsys):
    def fail_to_start(*args, **kwargs):
        raise OSError("missing Python")

    monkeypatch.setattr(run.subprocess, "Popen", fail_to_start)

    assert run._run_restore(threading.Event()) == 1
    assert "Fehler: Einspielen konnte nicht gestartet werden: missing Python" in capsys.readouterr().err
