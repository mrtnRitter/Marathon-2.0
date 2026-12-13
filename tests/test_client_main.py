import json
import logging
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
import types

import pytest

from marathon.client import __main__ as client_main
from marathon.client.local_state import Bootstrap, VersionState, save_server_data, save_version_state, version_exe


class FakeOps:
    def __init__(self):
        self.messages = []

    def message(self, title, text, error=False):
        self.messages.append((title, text, error))


def test_uninstall_closes_log_and_shows_message_before_scheduling_delete(tmp_path, monkeypatch):
    events = []
    log_handlers = []
    original_configure = client_main._configure_logging

    class UninstallOps(FakeOps):
        def confirm(self, title, text):
            return True

        def set_run_entry(self, name, command):
            pass

        def set_uninstall_entry(self, key, values):
            pass

        def message(self, title, text, error=False):
            if text == "Marathon-Worker wurde entfernt.":
                assert log_handlers and log_handlers[0].stream is None
                events.append("message")

        def schedule_delete(self, path):
            assert log_handlers and log_handlers[0].stream is None
            events.append("schedule")

    ops = UninstallOps()

    def configure_logging(base):
        original_configure(base)
        log_handlers.extend(
            handler for handler in logging.root.handlers
            if isinstance(handler, RotatingFileHandler)
        )

    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(client_main, "_configure_logging", configure_logging)
    monkeypatch.setattr(client_main, "windows_ops", lambda: ops)
    monkeypatch.setattr(client_main, "is_client_running", lambda: False)
    monkeypatch.setattr(client_main, "load_server_data", lambda base: None)
    monkeypatch.setattr(client_main, "_tagged_bootstrap", lambda executable: None)

    assert client_main.main(["--uninstall"]) == 0
    assert events == ["message", "schedule"]


def test_development_requires_run_or_uninstall(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    assert client_main.main([]) == 2
    assert "usage:" in capsys.readouterr().out
    log_text = (tmp_path / "logs" / "client.log").read_text(encoding="utf-8")
    assert f"Marathon-Worker {client_main.app_version} startet: {sys.executable}" in log_text


@pytest.mark.parametrize("include_version", [False, True])
def test_development_run_and_uninstall_use_bootstrap_and_saved_server_data(tmp_path, monkeypatch, include_version):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.delattr(sys, "frozen", raising=False)
    values = {"server_url": "https://server.example/", "root_ca_pem": "ca"}
    if include_version:
        values["client_version"] = "ignored"
    bootstrap_path = tmp_path / "bootstrap.json"
    bootstrap_path.write_text(json.dumps(values), encoding="utf-8")
    called = []
    monkeypatch.setattr(client_main, "run_client", lambda base, data: called.append((base, data)) or 7)
    assert client_main.main(["--run", "--bootstrap", str(bootstrap_path)]) == 7
    assert called == [(tmp_path, Bootstrap("https://server.example", "ca", client_main.app_version))]

    save_server_data(tmp_path, Bootstrap("https://server.example", "server ca", "1.0.0"))
    ops = FakeOps()
    monkeypatch.setattr(client_main, "windows_ops", lambda: ops)
    uninstall_calls = []
    monkeypatch.setattr(
        client_main,
        "uninstall",
        lambda base, actual_ops, running, root_ca_pem="": uninstall_calls.append(root_ca_pem) or 9,
    )
    assert client_main.main(["--uninstall"]) == 9
    assert uninstall_calls == ["server ca"]


@pytest.mark.parametrize("error_type", [OSError, ValueError])
def test_uninstall_tag_failure_passes_empty_certificate(tmp_path, monkeypatch, error_type):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(client_main, "load_server_data", lambda base: None)

    def fail_read(path):
        raise error_type("server data unavailable")

    monkeypatch.setattr(client_main, "read_tag", fail_read)
    ops = FakeOps()
    monkeypatch.setattr(client_main, "windows_ops", lambda: ops)
    passed_pem = []
    monkeypatch.setattr(
        client_main,
        "uninstall",
        lambda base, actual_ops, running, root_ca_pem: passed_pem.append(root_ca_pem) or 0,
    )

    assert client_main.main(["--uninstall"]) == 0
    assert passed_pem == [""]


def test_frozen_installer_reads_tagged_data(tmp_path, monkeypatch):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "download" / "client.exe"))
    monkeypatch.setattr(client_main, "load_server_data", lambda base: None)
    monkeypatch.setattr(client_main, "read_tag", lambda path: {"server_url": "https://server.example", "root_ca_pem": "ca"})
    monkeypatch.setattr(client_main, "is_installed_copy", lambda executable, base: False)
    monkeypatch.setattr(client_main, "is_client_running", lambda: False)
    ops = FakeOps()
    monkeypatch.setattr(client_main, "windows_ops", lambda: ops)
    calls = []
    monkeypatch.setattr(client_main, "install", lambda exe, data, base, actual_ops, running: calls.append((exe, data, base, actual_ops, running)) or 0)
    assert client_main.main([]) == 0
    assert calls and calls[0][1] == Bootstrap("https://server.example", "ca", client_main.app_version)


def test_frozen_installed_copy_prefers_server_file_over_exe_tag(tmp_path, monkeypatch):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MarathonWorker.exe"))
    saved = Bootstrap("https://saved.example", "saved ca", "1.0.0")
    save_server_data(tmp_path, saved)
    monkeypatch.setattr(client_main, "is_installed_copy", lambda executable, base: True)
    monkeypatch.setattr(client_main, "read_tag", lambda path: {"server_url": "https://tagged.example", "root_ca_pem": "tagged ca"})
    called = []
    monkeypatch.setattr(client_main, "run_client", lambda base, data: called.append(data) or 0)
    assert client_main.main(["--run"]) == 0
    assert called == [Bootstrap(saved.server_url, saved.root_ca_pem, client_main.app_version)]


@pytest.mark.parametrize("server_file", [None, "{invalid"])
def test_frozen_installed_copy_falls_back_to_exe_tag(tmp_path, monkeypatch, server_file):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "MarathonWorker.exe"))
    if server_file is not None:
        (tmp_path / "server.json").write_text(server_file, encoding="utf-8")
    monkeypatch.setattr(client_main, "is_installed_copy", lambda executable, base: True)
    monkeypatch.setattr(client_main, "read_tag", lambda path: {"server_url": "https://tagged.example", "root_ca_pem": "tagged ca"})
    called = []
    monkeypatch.setattr(client_main, "run_client", lambda base, data: called.append(data) or 0)
    assert client_main.main(["--run"]) == 0
    assert called == [Bootstrap("https://tagged.example", "tagged ca", client_main.app_version)]


def test_frozen_installer_without_tag_shows_download_message_and_returns_two(tmp_path, monkeypatch):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "download" / "client.exe"))
    monkeypatch.setattr(client_main, "is_installed_copy", lambda executable, base: False)
    monkeypatch.setattr(client_main, "read_tag", lambda path: None)
    ops = FakeOps()
    monkeypatch.setattr(client_main, "windows_ops", lambda: ops)
    assert client_main.main([]) == 2
    assert ops.messages == [(
        client_main.app_name,
        "Dieser Worker-Client enthält keine Serverdaten. Bitte über https://<Marathon-Adresse>/download herunterladen.",
        True,
    )]


def test_unfrozen_bootstrap_failure_returns_two(tmp_path, monkeypatch):
    monkeypatch.setattr(client_main, "client_dir", lambda: tmp_path)
    monkeypatch.setattr(client_main, "read_bootstrap", lambda path: (_ for _ in ()).throw(ValueError("ungültig")))
    assert client_main.main(["--run", "--bootstrap", str(tmp_path / "bootstrap.json")]) == 2


def test_main_import_does_not_import_pystray():
    assert "pystray" not in sys.modules
