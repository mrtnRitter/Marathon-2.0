"""Tests for runner CLI routing, help, trust, and mail commands."""

# IMPORTS
import re
import subprocess

import pytest

import run
from run_helpers import completed, ready_runner



def test_api_url_maps_wildcard_host_to_loopback():
    assert run._api_url("0.0.0.0", 8123) == "http://127.0.0.1:8123"


@pytest.mark.parametrize("host", ["::", ""])
def test_api_url_maps_other_wildcard_hosts_to_loopback(host):
    assert run._api_url(host, 8123) == "http://127.0.0.1:8123"


def test_help_lists_dev_option(capsys):
    with pytest.raises(SystemExit) as error:
        run.main(["--help"])
    assert error.value.code == 0
    output = capsys.readouterr().out
    assert "--dev" in output
    assert "Server mit Tray-Symbol starten (nur Windows)" in output
    assert set(re.findall(r"--[a-z][a-z-]*", output)) == {"--help", "--dev", "--trust", "--tray"}


def test_main_routes_test_dummy_code_through_database_command(monkeypatch):
    calls = []
    monkeypatch.setattr(run, "_test_dummy_code", lambda: 7)
    monkeypatch.setattr(run, "_run_single_database_command", lambda runner: calls.append(runner) or runner())

    assert run.main(["test-dummy-code"]) == 7
    assert len(calls) == 1
    assert calls[0]() == 7


def test_main_test_dummy_code_rejects_address(capsys):
    with pytest.raises(SystemExit) as error:
        run.main(["test-dummy-code", "a@b.c"])

    assert error.value.code == 2
    assert "test-dummy-code erwartet keine Adresse" in capsys.readouterr().err


def test_root_ca_prints_contents_without_starting_database(tmp_path, monkeypatch, capsys):
    cert = tmp_path / "root.crt"
    contents = "-----BEGIN CERTIFICATE-----\ncertificate-data\n-----END CERTIFICATE-----\n"
    cert.write_text(contents, encoding="utf-8")
    monkeypatch.setattr(run, "caddy_root_cert", cert)
    monkeypatch.setattr(
        run,
        "_run_single_database_command",
        lambda *_args, **_kwargs: pytest.fail("database command must not run"),
    )

    assert run.main(["root-ca"]) == 0
    assert capsys.readouterr().out == contents


def test_root_ca_missing_certificate_reports_error_without_starting_database(tmp_path, monkeypatch, capsys):
    cert = tmp_path / "missing.crt"
    monkeypatch.setattr(run, "caddy_root_cert", cert)
    monkeypatch.setattr(
        run,
        "_run_single_database_command",
        lambda *_args, **_kwargs: pytest.fail("database command must not run"),
    )

    assert run.main(["root-ca"]) == 1
    assert capsys.readouterr().err == (
        f"Fehler: Stammzertifikat fehlt ({cert}). Zuerst Marathon einmal starten.\n"
    )


def test_main_root_ca_rejects_address(capsys):
    with pytest.raises(SystemExit) as error:
        run.main(["root-ca", "x"])

    assert error.value.code == 2
    assert "root-ca erwartet keine Adresse" in capsys.readouterr().err


def test_trust_missing_certificate(tmp_path, monkeypatch, capsys):
    cert = tmp_path / "fehlt.crt"
    monkeypatch.setattr(run, "caddy_root_cert", cert)

    assert run.trust_certificate() == 1
    assert "Stammzertifikat fehlt" in capsys.readouterr().err


def test_trust_windows_calls_certutil(tmp_path, monkeypatch):
    cert = tmp_path / "root.crt"
    cert.write_text("certificate", encoding="utf-8")
    monkeypatch.setattr(run, "caddy_root_cert", cert)
    monkeypatch.setattr(run, "is_windows", True)
    calls = []

    def fake_run(command, timeout):
        calls.append((command, timeout))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run, "_run_command", fake_run)

    assert run.trust_certificate() == 0
    assert calls == [(["certutil", "-user", "-addstore", "Root", str(cert)], 120)]


def test_trust_windows_failure(tmp_path, monkeypatch, capsys):
    cert = tmp_path / "root.crt"
    cert.write_text("certificate", encoding="utf-8")
    monkeypatch.setattr(run, "caddy_root_cert", cert)
    monkeypatch.setattr(run, "is_windows", True)
    monkeypatch.setattr(run, "_run_command", lambda command, timeout: subprocess.CompletedProcess(command, 5))

    assert run.trust_certificate() == 1
    assert "Exit-Code 5" in capsys.readouterr().err


def test_trust_linux_prints_path(tmp_path, monkeypatch, capsys):
    cert = tmp_path / "root.crt"
    cert.write_text("certificate", encoding="utf-8")
    monkeypatch.setattr(run, "caddy_root_cert", cert)
    monkeypatch.setattr(run, "is_windows", False)

    assert run.trust_certificate() == 0
    output = capsys.readouterr().out
    assert str(cert) in output
    assert "update-ca-certificates" in output


def test_main_trust_skips_database(monkeypatch):
    monkeypatch.setattr(run, "start_database", lambda *args: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(run, "_validate_prerequisites", lambda *args: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(run, "trust_certificate", lambda: 0)

    assert run.main(["--trust"]) == 0


def test_help_lists_trust_option(monkeypatch, capsys):
    with pytest.raises(SystemExit) as error:
        run.main(["--help"])

    assert error.value.code == 0
    assert "--trust" in capsys.readouterr().out


def test_run_mail_test_calls_module(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, *, timeout):
        if command[1:2] == ["status"]:
            return completed(0)
        calls.append((command, timeout))
        return completed(7)

    monkeypatch.setattr(run, "_run_command", fake_run)
    assert run.main(["mail-test", "max@example.test"]) == 7
    assert calls == [([str(run.venv_python()), "-m", "marathon.server.mail", "test", "max@example.test"], 60)]


def test_run_mail_test_requires_address(ready_runner, monkeypatch):
    monkeypatch.setattr(run, "_run_command", lambda *args, **kwargs: pytest.fail("no subprocess expected"))
    with pytest.raises(SystemExit) as caught:
        run.main(["mail-test"])
    assert caught.value.code == 2


def test_run_admin_code_calls_module(ready_runner, monkeypatch):
    calls = []

    def fake_run(command, *, timeout):
        if command[1:2] == ["status"]:
            return completed(0)
        calls.append((command, timeout))
        return completed(7)

    monkeypatch.setattr(run, "_run_command", fake_run)
    assert run.main(["admin-code"]) == 7
    assert calls == [([str(run.venv_python()), "-m", "marathon.server.auth", "admin-code"], 60)]


def test_run_admin_code_rejects_address(ready_runner, monkeypatch, capsys):
    monkeypatch.setattr(run, "_run_command", lambda *args, **kwargs: pytest.fail("no subprocess expected"))
    with pytest.raises(SystemExit) as caught:
        run.main(["admin-code", "a@b.de"])
    assert caught.value.code == 2
    assert "admin-code erwartet keine Adresse" in capsys.readouterr().err


def patch_single_command_database(monkeypatch, calls, status_code=1, start_code=0, command_code=0):
    def fake_run(command, **kwargs):
        action = command[1]
        if action == "status":
            calls.append("status")
            return completed(status_code)
        if action == "start":
            calls.append("start")
            return completed(start_code)
        if action == "stop":
            calls.append("stop")
            return completed()
        if command[1:4] == ["-m", "marathon.server.db", "upgrade"]:
            calls.append("upgrade")
            return completed()
        if command[1:4] == ["-m", "marathon.server.auth", "admin-code"]:
            calls.append("admin-code")
            return completed(command_code)
        if command[1:4] == ["-m", "marathon.server.mail", "test"]:
            calls.append("mail-test")
            return completed(command_code)
        raise AssertionError(command)

    monkeypatch.setattr(run.subprocess, "run", fake_run)


def test_single_command_starts_upgrades_runs_and_stops_database(ready_runner, monkeypatch):
    calls = []
    patch_single_command_database(monkeypatch, calls)

    assert run.main(["admin-code"]) == 0
    assert calls == ["status", "start", "upgrade", "admin-code", "stop"]


def test_single_command_leaves_already_running_database_alone(ready_runner, monkeypatch):
    calls = []
    patch_single_command_database(monkeypatch, calls, status_code=0)

    assert run.main(["mail-test", "a@b.de"]) == 0
    assert calls == ["status", "mail-test"]


def test_single_command_failure_still_stops_database_and_returns_command_code(ready_runner, monkeypatch):
    calls = []
    patch_single_command_database(monkeypatch, calls, command_code=7)

    assert run.main(["admin-code"]) == 7
    assert calls == ["status", "start", "upgrade", "admin-code", "stop"]


def test_single_command_database_start_failure_skips_command(ready_runner, monkeypatch, capsys):
    calls = []
    patch_single_command_database(monkeypatch, calls, start_code=1)

    assert run.main(["admin-code"]) == 1
    assert calls == ["status", "start"]
    assert "Datenbank startet nicht, Details in .data/postgres.log" in capsys.readouterr().err


def test_single_command_keyboard_interrupt_still_stops_started_database(ready_runner, monkeypatch):
    calls = []
    patch_single_command_database(monkeypatch, calls)

    def interrupt_command():
        raise KeyboardInterrupt

    monkeypatch.setattr(run, "_admin_code", interrupt_command)

    assert run.main(["admin-code"]) == 0
    assert calls == ["status", "start", "upgrade", "stop"]


def test_single_command_keyboard_interrupt_during_database_start_cleans_up(ready_runner, monkeypatch):
    calls = []

    def interrupt_start(command, **kwargs):
        if command[1] == "status":
            calls.append("status")
            return completed(1)
        if command[1] == "start":
            calls.append("start")
            raise KeyboardInterrupt
        if command[1] == "stop":
            calls.append("stop")
            return completed()
        raise AssertionError(command)

    monkeypatch.setattr(run.subprocess, "run", interrupt_start)

    assert run.main(["admin-code"]) == 0
    assert calls == ["status", "start", "stop"]


def test_root_ca_preserves_certificate_bytes(tmp_path, monkeypatch, capsysbinary):
    cert = tmp_path / "root.crt"
    contents = b"-----BEGIN CERTIFICATE-----\r\ncertificate-data\r\n-----END CERTIFICATE-----\r\n"
    cert.write_bytes(contents)
    monkeypatch.setattr(run, "caddy_root_cert", cert)

    assert run.main(["root-ca"]) == 0
    assert capsysbinary.readouterr().out == contents
