"""Shared fixtures and helpers for runner tests."""

# IMPORTS
import os
import subprocess
from types import SimpleNamespace

import pytest

import run


# FUNC
@pytest.fixture
def ready_runner(tmp_path, monkeypatch):
    """Provide valid local paths and a deterministic server config."""
    venv = tmp_path / ".venv" / "bin" / "python"
    pg_ctl = tmp_path / "postgres" / "bin" / "pg_ctl"
    data_dir = tmp_path / ".data" / "postgres"
    password_file = tmp_path / ".data" / "postgres.pass"
    static_dir = tmp_path / "static"
    ui_dir = tmp_path / "ui"
    modules_dir = ui_dir / "node_modules"
    node = tmp_path / "node"
    for path in (venv, pg_ctl, node):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    data_dir.mkdir(parents=True)
    (data_dir / "PG_VERSION").write_text("18\n", encoding="utf-8")
    password_file.write_text("test-password", encoding="utf-8")
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    ui_dir.mkdir(exist_ok=True)
    modules_dir.mkdir()
    config = SimpleNamespace(
        host="127.0.0.1", port=8080,
        database=SimpleNamespace(host="127.0.0.1", port=5433),
    )
    monkeypatch.setattr(run, "venv_python", lambda: venv)
    monkeypatch.setattr(run, "pg_tool", lambda name: pg_ctl)
    monkeypatch.setattr(run, "pg_data_dir", data_dir)
    monkeypatch.setattr(run, "pg_password_file", password_file)
    monkeypatch.setattr(run, "pg_log_file", tmp_path / ".data" / "postgres.log")
    monkeypatch.setattr(run, "static_dir", static_dir)
    monkeypatch.setattr(run, "node_exe", lambda: node)
    monkeypatch.setattr(run, "ui_dir", ui_dir)
    monkeypatch.setattr(run, "ui_modules_dir", modules_dir)
    monkeypatch.setattr(run, "root_dir", tmp_path)
    monkeypatch.setattr(run, "load_server_config", lambda: config)
    monkeypatch.setattr(run, "node_env", lambda: {**os.environ})
    monkeypatch.setattr(run, "ui_command", lambda *args: ["vite"])
    return config


def completed(returncode=0):
    return subprocess.CompletedProcess(args=[], returncode=returncode)


class FakeProcess:
    def __init__(self, args=("python",), returncode=None, signal_returncode=None, interrupt_on_wait=False):
        self.args = list(args)
        self.returncode = returncode
        self.signal_returncode = signal_returncode
        self.interrupt_on_wait = interrupt_on_wait
        self.signals = []
        self.wait_timeouts = []
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.wait_timeouts.append(timeout)
        if self.interrupt_on_wait:
            self.interrupt_on_wait = False
            raise KeyboardInterrupt
        if self.returncode is None:
            raise subprocess.TimeoutExpired(self.args, timeout)
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)
        if self.signal_returncode is not None:
            self.returncode = self.signal_returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9
