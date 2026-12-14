"""Windows share-login regression tests."""

# IMPORTS
import logging
from threading import Event, Thread
from time import monotonic

import pytest

from marathon.common import share_login
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed, ensure_login


# TESTS
@pytest.fixture(autouse=True)
def clear_login_cache():
    with share_login._cache_lock:
        share_login._successful_logins.clear()
        share_login._warned_servers.clear()


def test_non_windows_login_is_a_noop(monkeypatch):
    monkeypatch.setattr(share_login, "os_name", "posix")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", lambda *args: pytest.fail("Windows API must not be called"))

    assert ensure_login("srv", "alice", "secret") is None


def test_successful_login_is_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", lambda *args: calls.append(args) or 0)

    ensure_login("SRV", "alice", "secret")
    ensure_login("srv", "alice", "secret")

    assert len(calls) == 1


def test_error_1219_warns_once_without_credentials(monkeypatch, caplog):
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", lambda *args: 1219)
    caplog.set_level(logging.WARNING)

    ensure_login("srv", "alice", "secret-one")
    ensure_login("SRV", "bob", "secret-two")

    assert caplog.text.count("bereits mit anderem Konto verbunden") == 1
    assert "srv" in caplog.text
    assert "alice" not in caplog.text and "bob" not in caplog.text
    assert "secret-one" not in caplog.text and "secret-two" not in caplog.text


@pytest.mark.parametrize("error_number", [1326, 86])
def test_invalid_credentials_raise_denied(monkeypatch, error_number):
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", lambda *args: error_number)

    with pytest.raises(ShareLoginDenied):
        ensure_login("srv", "alice", "secret")


def test_other_login_error_includes_number_without_password(monkeypatch):
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", lambda *args: 53)

    with pytest.raises(ShareLoginFailed) as raised:
        ensure_login("srv", "alice", "secret")

    assert "53" in str(raised.value)
    assert "secret" not in str(raised.value)


def test_hung_windows_call_times_out_without_blocking_process(monkeypatch):
    release = Event()
    entered = Event()

    def hang(*args):
        entered.set()
        release.wait(1)
        return 0

    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", hang)
    started = monotonic()
    try:
        with pytest.raises(ShareLoginFailed) as raised:
            ensure_login("srv", "alice", "secret", timeout_s=0.05)
        assert raised.value.error_number == 1460
        assert entered.is_set()
        assert monotonic() - started < 0.3
    finally:
        release.set()


def test_stop_releases_wait_while_windows_call_is_hung(monkeypatch):
    release = Event()
    entered = Event()
    stop = Event()

    def hang(*args):
        entered.set()
        release.wait(1)
        return 0

    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", hang)
    stopper = Thread(target=lambda: (entered.wait(0.5), stop.set()))
    stopper.start()
    started = monotonic()
    try:
        with pytest.raises(ShareLoginFailed) as raised:
            ensure_login("srv", "alice", "secret", timeout_s=1, stop=stop)
        assert raised.value.error_number == 995
        assert monotonic() - started < 0.3
    finally:
        release.set()
        stopper.join(0.5)
    assert not stopper.is_alive()
