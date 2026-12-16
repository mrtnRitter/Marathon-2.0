"""Windows share-login regression tests."""

# IMPORTS
from threading import Event, Thread, current_thread
from time import monotonic

import pytest

from marathon.common import share_login
from marathon.common.share_login import ShareLoginDenied, ShareLoginFailed, ensure_login


# TESTS
@pytest.fixture(autouse=True)
def clear_login_cache():
    with share_login._cache_lock:
        share_login._successful_logins.clear()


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


def test_windows_login_passes_password_before_username_on_both_attempts(monkeypatch):
    calls = []
    errors = iter([1219, 0])
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "WNetAddConnection2W", lambda *args: calls.append(args) or next(errors))
    monkeypatch.setattr(share_login, "WNetCancelConnection2W", lambda *args: 0)

    ensure_login("srv", "alice", "secret")

    assert [args[1:3] for args in calls] == [("secret", "alice"), ("secret", "alice")]


def test_error_1219_retries_and_caches_success(monkeypatch, caplog):
    calls = []
    errors = iter([1219, 0])
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "_connect", lambda *args: calls.append(("connect", *args)) or next(errors))
    monkeypatch.setattr(share_login, "_cancel", lambda server: calls.append(("cancel", server)) or 2250, raising=False)

    assert ensure_login("srv", "alice", "secret") is None
    assert ensure_login("srv", "alice", "secret") is None

    assert calls == [("connect", "srv", "alice", "secret"), ("cancel", "srv"), ("connect", "srv", "alice", "secret")]
    assert not caplog.records


def test_persistent_error_1219_fails_without_caching(monkeypatch, caplog):
    calls = []
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "_connect", lambda *args: calls.append(args) or 1219)
    monkeypatch.setattr(share_login, "_cancel", lambda server: 0, raising=False)

    for expected_calls in (2, 4):
        with pytest.raises(ShareLoginFailed) as raised:
            ensure_login("srv", "alice", "secret")
        assert raised.value.error_number == 1219
        assert str(raised.value) == "Anmeldung an srv nicht möglich: Windows ist bereits mit einem anderen Konto verbunden"
        assert len(calls) == expected_calls
    assert not caplog.records


def test_error_1219_followed_by_invalid_credentials_raises_denied(monkeypatch):
    errors = iter([1219, 1326])
    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "_connect", lambda *args: next(errors))
    monkeypatch.setattr(share_login, "_cancel", lambda server: 0, raising=False)

    with pytest.raises(ShareLoginDenied) as raised:
        ensure_login("srv", "alice", "secret")
    assert "secret" not in str(raised.value)


def test_error_1219_retries_even_if_cancel_raises(monkeypatch, caplog):
    errors = iter([1219, 0])

    def cancel(server):
        raise OSError(5, "secret")

    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "_connect", lambda *args: next(errors))
    monkeypatch.setattr(share_login, "_cancel", cancel, raising=False)

    assert ensure_login("srv", "alice", "secret") is None
    assert next(errors, None) is None
    assert not caplog.records


@pytest.mark.parametrize("stop_retry, timeout_s, expected_error", [(False, 0.2, 1460), (True, 2, 995)])
def test_hung_retry_after_error_1219_respects_timeout_and_stop(monkeypatch, stop_retry, timeout_s, expected_error):
    release = Event()
    entered = Event()
    stop = Event()
    retries = []
    errors = iter([1219, 0])

    def connect(*args):
        error = next(errors)
        if error == 0:
            retries.append(current_thread())
            entered.set()
            release.wait(2)
        return error

    def request_stop():
        if entered.wait(0.5):
            stop.set()

    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "_connect", connect)
    monkeypatch.setattr(share_login, "_cancel", lambda server: 0, raising=False)
    stopper = Thread(target=request_stop) if stop_retry else None
    if stopper is not None:
        stopper.start()
    started = monotonic()
    try:
        with pytest.raises(ShareLoginFailed) as raised:
            ensure_login("srv", "alice", "secret", timeout_s=timeout_s, stop=stop if stop_retry else None)
        assert raised.value.error_number == expected_error
        assert entered.is_set()
        assert monotonic() - started < 1
    finally:
        release.set()
        if stopper is not None:
            stopper.join(1)
        for worker in retries:
            worker.join(1)
            assert not worker.is_alive()


@pytest.mark.parametrize("blocked_call", ["first_connect", "cancel"])
@pytest.mark.parametrize("expected_error", [995, 1460])
def test_aborted_1219_does_not_start_another_network_call(monkeypatch, blocked_call, expected_error):
    entered = Event()
    release = Event()
    stop = Event() if expected_error == 995 else None
    calls = []
    workers = []

    def block_if_selected(call):
        if call == blocked_call:
            workers.append(current_thread())
            entered.set()
            release.wait(3)

    def connect(*args):
        call = "retry" if calls else "first_connect"
        calls.append(call)
        block_if_selected(call)
        return 1219 if call == "first_connect" else 0

    def cancel(server):
        calls.append("cancel")
        block_if_selected("cancel")
        return 0

    def request_stop():
        if entered.wait(1):
            stop.set()

    monkeypatch.setattr(share_login, "os_name", "nt")
    monkeypatch.setattr(share_login, "_connect", connect)
    monkeypatch.setattr(share_login, "_cancel", cancel)
    stopper = Thread(target=request_stop) if stop is not None else None
    if stopper is not None:
        stopper.start()
    try:
        with pytest.raises(ShareLoginFailed) as raised:
            ensure_login("srv", "alice", "secret", timeout_s=2 if stop is not None else 0.2, stop=stop)
        assert raised.value.error_number == expected_error
        assert entered.is_set()
    finally:
        release.set()
        if stopper is not None:
            stopper.join(1)
        for worker in workers:
            worker.join(1)
            assert not worker.is_alive()

    assert calls == (["first_connect"] if blocked_call == "first_connect" else ["first_connect", "cancel"])
    with share_login._cache_lock:
        assert not share_login._successful_logins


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
