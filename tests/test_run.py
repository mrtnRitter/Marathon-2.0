"""Tests for the local Marathon runner lifecycle."""

# IMPORTS
import io
import os
import signal
import socket
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import build
import run
import marathon.server.__main__ as server_main
from run_helpers import FakeProcess, completed, ready_runner



def test_main_orders_database_migration_server_and_stop(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        if command[1:2] == ["status"]:
            calls.append("status")
            return completed(1)
        if command[1:2] == ["start"]:
            calls.append("start")
            assert command[command.index("-o") + 1] == "-p 5433 -h 127.0.0.1"
            return completed()
        if command[1:4] == ["-m", "marathon.server.db", "upgrade"]:
            calls.append("upgrade")
            return completed()
        if command[1:2] == ["stop"]:
            calls.append("stop")
            return completed()
        raise AssertionError(command)

    monkeypatch.setattr(run.subprocess, "run", fake_run)
    process = SimpleNamespace(args=["python", "-m", "marathon.server"], returncode=0)
    monkeypatch.setattr(run, "_start_child", lambda command, **kwargs: process)
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)
    monkeypatch.setattr(run, "_wait_child", lambda child, stop_event, restart_event=None: calls.append("server") or 0)

    assert run.main([]) == 0
    assert calls == ["status", "start", "upgrade", "server", "stop"]


def test_main_stops_database_after_server_keyboard_interrupt(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command[1])
        return completed(1 if command[1] == "status" else 0)

    def interrupt_server(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(run.subprocess, "run", fake_run)
    process = FakeProcess(args=("python", "-m", "marathon.server"), signal_returncode=0)
    monkeypatch.setattr(run, "_start_child", lambda command, **kwargs: process)
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)
    monkeypatch.setattr(run, "_wait_child", interrupt_server)

    assert run.main([]) == 0
    assert calls == ["status", "start", "-m", "stop"]
    assert process.signals == [signal.SIGINT]


def test_main_cleans_database_if_start_is_interrupted(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        if command[1] == "status":
            calls.append("status")
            return completed(1)
        if command[1] == "start":
            calls.append("start")
            raise KeyboardInterrupt
        if command[1] == "stop":
            calls.append("stop")
            return completed(1)
        raise AssertionError(command)

    monkeypatch.setattr(run.subprocess, "run", fake_run)

    assert run.main([]) == 0
    assert calls == ["status", "start", "stop", "status"]


def test_main_stops_database_after_failed_upgrade(ready_runner, monkeypatch, capsys):
    calls = []

    def fake_run(command, **kwargs):
        if command[1] == "status":
            return completed(1)
        if command[1] == "start":
            return completed()
        if command[1] == "-m":
            calls.append("upgrade")
            return completed(2)
        if command[1] == "stop":
            calls.append("stop")
            return completed()
        raise AssertionError(command)

    monkeypatch.setattr(run.subprocess, "run", fake_run)

    assert run.main([]) == 1
    assert calls == ["upgrade", "stop"]
    assert "Fehler" in capsys.readouterr().err


def test_main_does_not_stop_database_when_start_fails(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command[1])
        return completed(1)

    monkeypatch.setattr(run.subprocess, "run", fake_run)
    monkeypatch.setattr(run.subprocess, "call", lambda *args, **kwargs: 0)

    assert run.main([]) == 1
    assert calls == ["status", "start"]


def test_stop_database_falls_back_to_immediate_when_fast_fails(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[1] == "stop" and "-m" in command and command[command.index("-m") + 1] == "fast":
            return completed(1)
        if command[1] == "status":
            return completed(0)
        return completed()

    monkeypatch.setattr(run.subprocess, "run", fake_run)

    run.stop_database()

    assert [command[command.index("-m") + 1] for command in calls if "-m" in command] == ["fast", "immediate"]
    assert calls[1][1] == "status"


def test_stop_database_uses_immediate_after_interrupt(ready_runner, monkeypatch):
    events = []

    def fake_run(command, **kwargs):
        if command[1] == "stop":
            mode = command[command.index("-m") + 1]
            events.append(mode)
            if mode == "fast":
                raise KeyboardInterrupt
            return completed(1)
        if command[1] == "status":
            events.append("status")
            return completed(1)
        raise AssertionError(command)

    monkeypatch.setattr(run.subprocess, "run", fake_run)

    run.stop_database()

    assert events == ["fast", "status", "immediate", "status"]


def test_dev_kills_unresponsive_server_then_stops_database(ready_runner, monkeypatch):
    config = ready_runner
    config.host = "0.0.0.0"
    config.port = 8123
    events = []

    class Server:
        args = ["python", "-m", "marathon.server"]
        returncode = None

        def poll(self):
            return self.returncode

        def send_signal(self, sig):
            events.append(f"signal-{sig}")

        def wait(self, timeout):
            events.append(f"wait-{timeout:g}")
            if timeout == 10:
                raise subprocess.TimeoutExpired("server", timeout)
            self.returncode = -9
            return self.returncode

        def kill(self):
            events.append("kill")

    server = Server()
    vite = FakeProcess(args=("vite",), returncode=0)

    def fake_run(command, **kwargs):
        if command[1] == "status":
            return completed(1)
        if command[1] == "start":
            return completed()
        if command[1] == "-m":
            return completed()
        if command[1] == "stop":
            events.append("db-stop")
            return completed()
        raise AssertionError(command)

    def fake_start_child(command, **kwargs):
        if command[-1:] == ["marathon.server"]:
            events.append("server-start")
            return server
        events.append("vite-start")
        assert kwargs["env"]["MARATHON_API_URL"] == "http://127.0.0.1:8123"
        return vite

    monkeypatch.setattr(run.subprocess, "run", fake_run)
    monkeypatch.setattr(run, "_start_child", fake_start_child)
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)

    assert run.main(["--dev"]) == 0
    assert events == ["server-start", "vite-start", f"signal-{signal.SIGINT}", "wait-10", "kill", "wait-5", "db-stop"]


def test_postgres_start_stop_integration(tmp_path, monkeypatch):
    bin_dir = Path(os.environ.get("MARATHON_TEST_PG_BIN", build.pg_bin_dir))
    tool_suffix = ".exe" if os.name == "nt" else ""
    required_tools = [bin_dir / f"{name}{tool_suffix}" for name in ("initdb", "pg_ctl", "postgres")]
    if not all(path.is_file() for path in required_tools):
        pytest.skip("PostgreSQL-Programme fehlen")
    if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("initdb kann nicht als root ausgeführt werden")

    data_dir = tmp_path / ".data"
    pg_data_dir = data_dir / "postgres"
    password_file = data_dir / "postgres.pass"
    log_file = data_dir / "postgres.log"
    monkeypatch.setattr(build, "data_dir", data_dir)
    monkeypatch.setattr(build, "pg_data_dir", pg_data_dir)
    monkeypatch.setattr(build, "pg_password_file", password_file)
    monkeypatch.setattr(build, "pg_bin_dir", bin_dir)
    monkeypatch.setattr(run, "pg_data_dir", pg_data_dir)
    monkeypatch.setattr(run, "pg_password_file", password_file)
    monkeypatch.setattr(run, "pg_log_file", log_file)
    monkeypatch.setattr(run, "pg_tool", build.pg_tool)

    build.init_database()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    config = SimpleNamespace(
        host="127.0.0.1", port=8080,
        database=SimpleNamespace(host="127.0.0.1", port=port),
    )
    try:
        run.start_database(config)
        run.stop_database()
    finally:
        status = subprocess.run(
            [str(bin_dir / f"pg_ctl{tool_suffix}"), "status", "-D", str(pg_data_dir)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    assert status.returncode != 0


def test_watch_console_restart():
    stop_event = threading.Event()
    restart_event = threading.Event()
    thread = run._watch_console(stop_event, io.StringIO("restart\n"), restart_event)
    thread.join(timeout=1)

    assert not thread.is_alive()
    assert restart_event.is_set()
    assert not stop_event.is_set()


def test_start_server_restarts_on_exit_75(monkeypatch, capsys):
    processes = [FakeProcess(returncode=75), FakeProcess(returncode=0)]
    starts = []
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: starts.append(args[0]) or processes.pop(0))
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 2
    assert "Server wird neu gestartet …" in capsys.readouterr().out


def test_start_server_clears_restart_event_before_new_child(monkeypatch):
    starts = []
    processes = [FakeProcess(returncode=75), FakeProcess(returncode=0)]

    def start_child(*args, **kwargs):
        starts.append(args[0])
        return processes.pop(0)

    def request_restart(stop_event, restart_event=None):
        restart_event.set()

    monkeypatch.setattr(run, "_start_child", start_child)
    monkeypatch.setattr(run, "_watch_console", request_restart)

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 2


def test_start_server_restart_command(monkeypatch, capsys):
    events = {}
    starts = []

    class ExitsWithoutSignal(FakeProcess):
        def wait(self, timeout=None):
            self.wait_timeouts.append(timeout)
            self.returncode = 9
            return self.returncode

    first = ExitsWithoutSignal()
    second = FakeProcess(signal_returncode=0)

    def start_child(*args, **kwargs):
        process = first if not starts else second
        starts.append(args[0])
        if len(starts) == 2:
            events["stop_event"].set()
        return process

    def watch_console(stop_event, restart_event=None):
        events["stop_event"] = stop_event
        restart_event.set()

    monkeypatch.setattr(run, "_start_child", start_child)
    monkeypatch.setattr(run, "_watch_console", watch_console)

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 2
    assert first.signals == [signal.SIGINT]
    assert second.signals == [signal.SIGINT]
    assert "Server wird neu gestartet …" in capsys.readouterr().out


def test_stop_wins_over_restart(monkeypatch):
    starts = []
    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: starts.append(args[0]) or FakeProcess(returncode=75))

    def stop_and_restart(stop_event, restart_event=None):
        stop_event.set()
        restart_event.set()

    monkeypatch.setattr(run, "_watch_console", stop_and_restart)

    assert run.start_server(Path("python")) == 75
    assert len(starts) == 1


def test_start_server_restart_child_ignores_stop(monkeypatch, capsys):
    events = {}
    starts = []
    first = FakeProcess()
    second = FakeProcess(signal_returncode=0)
    original_wait_child = run._wait_child

    def start_child(*args, **kwargs):
        process = first if not starts else second
        starts.append(args[0])
        if len(starts) == 2:
            events["stop_event"].set()
        return process

    def watch_console(stop_event, restart_event=None):
        events["stop_event"] = stop_event
        restart_event.set()

    def bounded_wait(process, stop_event, grace_s=10.0, restart_event=None):
        if restart_event is None:
            process.returncode = 75
            return process.returncode
        return original_wait_child(process, stop_event, grace_s=0.01, restart_event=restart_event)

    monkeypatch.setattr(run, "_start_child", start_child)
    monkeypatch.setattr(run, "_watch_console", watch_console)
    monkeypatch.setattr(run, "_wait_child", bounded_wait)

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 2
    assert first.signals == [signal.SIGINT]
    assert first.killed
    assert "Server wird neu gestartet …" in capsys.readouterr().out


def test_dev_restart_keeps_vite(ready_runner, monkeypatch, capsys):
    events = {}
    server_starts = []
    vite_starts = []

    class StopsOnPoll(FakeProcess):
        def poll(self):
            events["stop_event"].set()
            return None

    first_server = FakeProcess(args=("python", "-m", "marathon.server"), returncode=75)
    second_server = StopsOnPoll(args=("python", "-m", "marathon.server"), signal_returncode=0)
    vite = FakeProcess(args=("vite",))

    def start_child(command, **kwargs):
        if command[-1:] == ["marathon.server"]:
            process = first_server if not server_starts else second_server
            server_starts.append(command)
            return process
        vite_starts.append(command)
        return vite

    monkeypatch.setattr(run, "_start_child", start_child)
    def watch_console(stop_event, restart_event=None):
        events["stop_event"] = stop_event

    monkeypatch.setattr(run, "_watch_console", watch_console)
    monkeypatch.setattr(run, "node_env", lambda: {})
    monkeypatch.setattr(run, "ui_command", lambda *args: ["vite"])

    assert run.start_dev(ready_runner, Path("python")) == 0
    assert len(server_starts) == 2
    assert len(vite_starts) == 1
    assert vite.returncode == -15
    assert "Server wird neu gestartet …" in capsys.readouterr().out


def test_main_returns_75_on_restart(tmp_path, monkeypatch):
    app = SimpleNamespace(
        state=SimpleNamespace(
            shutdown_event=threading.Event(),
            live_hub=SimpleNamespace(close_streams=lambda: None),
        )
    )
    config = SimpleNamespace(
        host="127.0.0.1", port=8080, engine=None, server_worker=None,
        worker_client=SimpleNamespace(require_admin_approval=True),
        edit_lock=SimpleNamespace(ttl_s=120),
        instance=SimpleNamespace(role="prod"),
        packages=SimpleNamespace(trusted_keys=()),
    )
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").touch()
    monkeypatch.setattr(server_main, "load_server_config", lambda: config)
    monkeypatch.setattr(server_main, "default_static_dir", static_dir)
    monkeypatch.setattr(server_main, "create_app", lambda **kwargs: app)

    def request_restart(app, host, port):
        app.state.request_restart = lambda: setattr(app.state, "restart_requested", True)
        app.state.request_restart()

    monkeypatch.setattr(server_main, "serve", request_restart)

    assert server_main.main() == 75

    monkeypatch.setattr(server_main, "serve", lambda app, host, port: None)
    assert server_main.main() == 0


def test_main_stops_database_after_kill_wait_timeout(ready_runner, monkeypatch, capsys):
    class StuckProcess(FakeProcess):
        def kill(self):
            self.killed = True

    events = []
    process = StuckProcess(args=("python", "-m", "marathon.server"))

    def fake_run(command, **kwargs):
        if command[1] == "status":
            return completed(1)
        if command[1] == "start":
            return completed()
        if command[1] == "-m":
            return completed()
        if command[1] == "stop":
            events.append("db-stop")
            return completed()
        raise AssertionError(command)

    def stop_console(stop_event, stream=None, restart_event=None):
        stop_event.set()
        return None

    monkeypatch.setattr(run.subprocess, "run", fake_run)
    monkeypatch.setattr(run, "_start_child", lambda command, **kwargs: process)
    monkeypatch.setattr(run, "_watch_console", stop_console)

    assert run.main([]) == 1
    assert process.killed
    assert events == ["db-stop"]
    assert "Zeitlimit beim Beenden des Servers überschritten: python" in capsys.readouterr().err


@pytest.mark.parametrize("updater_exit_code", [0, 1])
def test_start_server_runs_updater_then_restarts(ready_runner, monkeypatch, capsys, updater_exit_code):
    server_processes = [FakeProcess(returncode=76), FakeProcess(returncode=0)]
    starts = []
    updater_calls = []

    def start_child(command, **kwargs):
        starts.append(command)
        return server_processes.pop(0)

    class UpdaterProcess:
        def wait(self, timeout=None):
            return updater_exit_code

    def popen(command, **kwargs):
        updater_calls.append((command, kwargs))
        return UpdaterProcess()

    monkeypatch.setattr(run, "_start_child", start_child)
    monkeypatch.setattr(run, "_watch_console", lambda stop_event, restart_event=None: None)
    monkeypatch.setattr(run.subprocess, "Popen", popen)

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 2
    assert updater_calls == [
        ([run.sys.executable, "-m", "marathon.updater"], {"cwd": run.root_dir})
    ]
    assert "Update wird installiert …" in capsys.readouterr().out


def test_start_server_does_not_restart_if_stopped_during_update(ready_runner, monkeypatch):
    state = {}
    starts = []

    class UpdaterProcess:
        def wait(self, timeout=None):
            state["stop_event"].set()
            return 0

    def watch_console(stop_event, restart_event=None):
        state["stop_event"] = stop_event

    monkeypatch.setattr(run, "_start_child", lambda *args, **kwargs: starts.append(args[0]) or FakeProcess(returncode=76))
    monkeypatch.setattr(run, "_watch_console", watch_console)
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: UpdaterProcess())

    assert run.start_server(Path("python")) == 0
    assert len(starts) == 1


def test_run_updater_times_out_kills_process_and_reports_error(monkeypatch, capsys):
    class StuckUpdater:
        def __init__(self):
            self.wait_timeouts = []
            self.killed = False

        def wait(self, timeout=None):
            self.wait_timeouts.append(timeout)
            raise subprocess.TimeoutExpired("updater", timeout)

        def kill(self):
            self.killed = True

    process = StuckUpdater()
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: process)

    assert run._run_updater(threading.Event(), timeout_s=0.001) == 1
    assert process.killed
    assert process.wait_timeouts
    assert all(timeout <= 5 for timeout in process.wait_timeouts)
    assert "Fehler: Update überschritt das Zeitlimit" in capsys.readouterr().err


def test_run_updater_continues_after_keyboard_interrupt(monkeypatch):
    stop_event = threading.Event()

    class InterruptOnceUpdater:
        def __init__(self):
            self.wait_timeouts = []

        def wait(self, timeout=None):
            self.wait_timeouts.append(timeout)
            if len(self.wait_timeouts) == 1:
                raise KeyboardInterrupt
            return 0

    process = InterruptOnceUpdater()
    monkeypatch.setattr(run.subprocess, "Popen", lambda *args, **kwargs: process)

    assert run._run_updater(stop_event) == 0
    assert stop_event.is_set()
    assert len(process.wait_timeouts) == 2
    assert 7199 <= process.wait_timeouts[0] <= 7200


def test_run_updater_reports_start_error(monkeypatch, capsys):
    def fail_to_start(*args, **kwargs):
        raise OSError("executable missing")

    monkeypatch.setattr(run.subprocess, "Popen", fail_to_start)

    assert run._run_updater(threading.Event()) == 1
    assert capsys.readouterr().err.strip() == (
        "Fehler: Updater konnte nicht gestartet werden: executable missing"
    )
