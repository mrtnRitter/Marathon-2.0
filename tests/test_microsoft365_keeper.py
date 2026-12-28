"""Background Microsoft 365 token renewal tests."""

# IMPORTS
import logging
from threading import Event
from time import monotonic, sleep

from marathon.server import app as server_app
from marathon.server import microsoft365
from marathon.server import microsoft365_keeper
from marathon.server.config import Microsoft365Config


# TEST HELPERS
class _Connection:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _Engine:
    def connect(self):
        return _Connection()


def _keeper(monkeypatch, config, *, token=True, refresh=None):
    monkeypatch.setattr(
        microsoft365_keeper.settings_writes,
        "get_microsoft365_config",
        lambda connection: config,
    )
    monkeypatch.setattr(microsoft365_keeper.microsoft365, "refresh_token_is_set", lambda: token)
    return microsoft365_keeper.Microsoft365Keeper(lambda: _Engine(), refresh=refresh)


# TESTS
def test_run_once_skips_without_configuration(monkeypatch):
    calls = []
    keeper = _keeper(monkeypatch, Microsoft365Config(), refresh=lambda config: calls.append(config))

    keeper.run_once()

    assert calls == []


def test_run_once_skips_without_account(monkeypatch):
    calls = []
    config = Microsoft365Config("tenant", "client", "")
    keeper = _keeper(monkeypatch, config, refresh=lambda value: calls.append(value))

    keeper.run_once()

    assert calls == []


def test_run_once_skips_without_refresh_token(monkeypatch):
    calls = []
    config = Microsoft365Config("tenant", "client", "user@example.com")
    keeper = _keeper(monkeypatch, config, token=False, refresh=lambda value: calls.append(value))

    keeper.run_once()

    assert calls == []


def test_run_once_refreshes_connected_account(monkeypatch):
    config = Microsoft365Config("tenant", "client", "user@example.com")
    calls = []
    keeper = _keeper(monkeypatch, config, refresh=lambda value: calls.append(value))

    keeper.run_once()

    assert calls == [config]



def test_run_once_uses_default_refresh_with_timeout(monkeypatch):
    config = Microsoft365Config("tenant", "client", "user@example.com")
    keeper = _keeper(monkeypatch, config, refresh=None)
    calls = []
    monkeypatch.setattr(
        microsoft365_keeper.microsoft365,
        "refresh_now",
        lambda value, **kwargs: calls.append((value, kwargs)),
    )

    keeper.run_once()

    assert calls == [(config, {"timeout_s": 10.0})]


def test_run_once_logs_database_errors_without_raising(monkeypatch, caplog):
    def fail(_connection):
        raise LookupError("database unavailable")

    monkeypatch.setattr(microsoft365_keeper.settings_writes, "get_microsoft365_config", fail)
    keeper = microsoft365_keeper.Microsoft365Keeper(lambda: _Engine())

    with caplog.at_level(logging.WARNING, logger="marathon.server.microsoft365_keeper"):
        keeper.run_once()

    assert "LookupError" in caplog.text


def test_run_once_logs_microsoft365_and_unexpected_errors(monkeypatch, caplog):
    config = Microsoft365Config("tenant", "client", "user@example.com")
    for error, expected in (
        (microsoft365.Microsoft365Error("renewal failed"), "renewal failed"),
        (RuntimeError("unexpected"), "RuntimeError"),
    ):
        def fail(_config, error=error):
            raise error

        keeper = _keeper(monkeypatch, config, refresh=fail)
        with caplog.at_level(logging.WARNING, logger="marathon.server.microsoft365_keeper"):
            keeper.run_once()
        assert expected in caplog.text
        caplog.clear()


def test_stop_interrupts_initial_wait(monkeypatch):
    keeper = microsoft365_keeper.Microsoft365Keeper(
        lambda: _Engine(), first_delay_s=60, interval_s=60
    )
    keeper.start()
    started = monotonic()

    assert keeper.stop(timeout_s=0.5) is True
    assert monotonic() - started < 1


def test_short_delays_run_multiple_times_after_refresh_error(monkeypatch):
    calls = []

    def refresh(config):
        calls.append(config)
        if len(calls) == 1:
            raise RuntimeError("temporary failure")

    keeper = microsoft365_keeper.Microsoft365Keeper(
        lambda: _Engine(), first_delay_s=0.01, interval_s=0.01, refresh=refresh,
    )
    monkeypatch.setattr(microsoft365_keeper.settings_writes, "get_microsoft365_config", lambda connection: Microsoft365Config("tenant", "client", "user@example.com"))
    monkeypatch.setattr(microsoft365_keeper.microsoft365, "refresh_token_is_set", lambda: True)
    keeper.start()
    deadline = monotonic() + 1
    while len(calls) < 2 and monotonic() < deadline:
        sleep(0.005)

    assert keeper.stop(timeout_s=0.5) is True
    assert len(calls) >= 2


def test_stop_times_out_while_refresh_is_blocked(monkeypatch):
    entered = Event()
    release = Event()
    config = Microsoft365Config("tenant", "client", "user@example.com")

    def blocked_refresh(_config):
        entered.set()
        release.wait()

    monkeypatch.setattr(microsoft365_keeper.settings_writes, "get_microsoft365_config", lambda connection: config)
    monkeypatch.setattr(microsoft365_keeper.microsoft365, "refresh_token_is_set", lambda: True)
    keeper = microsoft365_keeper.Microsoft365Keeper(lambda: _Engine(), first_delay_s=0, refresh=blocked_refresh)
    keeper.start()
    assert entered.wait(0.5)
    started = monotonic()

    assert keeper.stop(timeout_s=0.2) is False
    assert monotonic() - started < 0.5
    release.set()
    deadline = monotonic() + 1
    while keeper._thread.is_alive() and monotonic() < deadline:
        sleep(0.005)
    assert not keeper._thread.is_alive()


def test_create_app_without_option_does_not_start_keeper(monkeypatch, db_engine, tmp_path):
    instances = []

    class FakeKeeper:
        def __init__(self, *args, **kwargs):
            instances.append(self)

        def start(self):
            raise AssertionError("keeper should not start")

    monkeypatch.setattr(server_app, "Microsoft365Keeper", FakeKeeper, raising=False)
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = server_app.create_app(engine=db_engine, static_dir=static_dir)

    from fastapi.testclient import TestClient

    with TestClient(app):
        assert app.state.run_mail_keeper is False
    assert instances == []
