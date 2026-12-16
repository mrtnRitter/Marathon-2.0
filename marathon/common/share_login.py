"""Windows network-share authentication for the current process."""

# IMPORTS
from contextlib import suppress
import ctypes
from ctypes import POINTER, Structure, byref, c_int, c_uint, c_ulong, c_wchar_p
from hashlib import sha256
import os
import threading
from time import monotonic


# CONFIG
os_name = os.name
_connect_temporary = 0x00000004
_resource_type_disk = 1
_timeout_error = 1460
_stopped_error = 995
_credential_conflict_error = 1219


# STATIC
class _NetResourceW(Structure):
    _fields_ = [
        ("dwScope", c_ulong),
        ("dwType", c_ulong),
        ("dwDisplayType", c_ulong),
        ("dwUsage", c_ulong),
        ("lpLocalName", c_wchar_p),
        ("lpRemoteName", c_wchar_p),
        ("lpComment", c_wchar_p),
        ("lpProvider", c_wchar_p),
    ]


if os.name == "nt":
    _mpr = ctypes.WinDLL("mpr", use_last_error=True)
    WNetAddConnection2W = _mpr.WNetAddConnection2W
    WNetAddConnection2W.argtypes = [POINTER(_NetResourceW), c_wchar_p, c_wchar_p, c_ulong]
    WNetAddConnection2W.restype = c_uint
    WNetCancelConnection2W = _mpr.WNetCancelConnection2W
    WNetCancelConnection2W.argtypes = [c_wchar_p, c_ulong, c_int]
    WNetCancelConnection2W.restype = c_uint
else:
    WNetAddConnection2W = None
    WNetCancelConnection2W = None

_cache_lock = threading.Lock()
_successful_logins: set[tuple[str, str, str]] = set()


# EXCEPTIONS
class ShareLoginDenied(Exception):
    """Raised when Windows rejects the supplied account or password."""

    def __init__(self, server: str):
        super().__init__(f"Anmeldung an {server} fehlgeschlagen: Benutzername oder Passwort falsch")


class ShareLoginFailed(Exception):
    """Raised when share login times out, stops, or fails for another reason."""

    def __init__(self, server: str, error_number: int):
        self.error_number = error_number
        reason = (
            "Windows ist bereits mit einem anderen Konto verbunden"
            if error_number == _credential_conflict_error else error_number
        )
        super().__init__(f"Anmeldung an {server} nicht möglich: {reason}")


# FUNC
def _error_number(error: BaseException) -> int:
    """Return a numeric system error without including the original exception text."""
    number = getattr(error, "winerror", None) or getattr(error, "errno", None)
    return number if isinstance(number, int) and number > 0 else 1


def _connect(server: str, username: str, password: str) -> int:
    """Connect to a server IPC share using a temporary Windows connection."""
    if WNetAddConnection2W is None:
        raise OSError(1, "Windows network API unavailable")
    remote_name = f"\\\\{server}\\IPC$"
    resource = _NetResourceW()
    resource.dwType = _resource_type_disk
    resource.lpRemoteName = remote_name
    return int(WNetAddConnection2W(byref(resource), password, username, _connect_temporary))


def _cancel(server: str) -> int:
    """Cancel only the server IPC connection, without forcing it closed."""
    if WNetCancelConnection2W is None:
        raise OSError(1, "Windows network API unavailable")
    return int(WNetCancelConnection2W(f"\\\\{server}\\IPC$", 0, False))


def _login_key(server: str, username: str, password: str) -> tuple[str, str, str]:
    return server.casefold(), username, sha256(password.encode("utf-8")).hexdigest()


def ensure_login(
    server: str,
    username: str,
    password: str,
    timeout_s: float = 30,
    stop: threading.Event | None = None,
) -> None:
    """Log into a Windows file server without waiting past the timeout or stop event."""
    if os_name != "nt":
        return

    key = _login_key(server, username, password)
    with _cache_lock:
        if key in _successful_logins:
            return

    result: dict[str, int | float] = {}
    completed = threading.Event()

    def abort_error() -> int:
        if stop is not None and stop.is_set():
            return _stopped_error
        return _timeout_error if monotonic() >= deadline else 0

    def connect() -> None:
        try:
            error_number = _connect(server, username, password)
            if error_number == _credential_conflict_error:
                error_number = abort_error()
                if not error_number:
                    with suppress(Exception):
                        _cancel(server)
                    error_number = abort_error() or _connect(server, username, password)
            result["error_number"] = error_number
        except Exception as error:
            result["error_number"] = _error_number(error)
        finally:
            result["completed_at"] = monotonic()
            completed.set()

    if stop is not None and stop.is_set():
        raise ShareLoginFailed(server, _stopped_error)
    deadline = monotonic() + max(0.0, timeout_s)
    worker = threading.Thread(target=connect, name="marathon-share-login", daemon=True)
    worker.start()
    while True:
        if stop is not None and stop.is_set():
            raise ShareLoginFailed(server, _stopped_error)
        if completed.is_set():
            if result["completed_at"] > deadline:
                raise ShareLoginFailed(server, _timeout_error)
            error_number = int(result["error_number"])
            break
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ShareLoginFailed(server, _timeout_error)
        completed.wait(min(remaining, 0.01))

    if error_number in {1326, 86}:
        raise ShareLoginDenied(server)
    if error_number != 0:
        raise ShareLoginFailed(server, error_number)

    with _cache_lock:
        _successful_logins.add(key)
