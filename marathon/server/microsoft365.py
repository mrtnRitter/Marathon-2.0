"""Microsoft 365 OAuth token handling for Marathon."""

# IMPORTS
import base64
import hashlib
import json
import logging
import os
import secrets
import socket
import ssl
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from marathon.server import config as server_config
from marathon.server.config import Microsoft365Config

# CONFIG
app_name = "marathon-microsoft365"
app_version = "2.0.0"
graph_scope = "openid email offline_access https://graph.microsoft.com/Mail.Send"
request_timeout_s = 10.0
_token_lock = threading.Lock()
_cache_lock = threading.Lock()
_file_lock = threading.Lock()
_file_writer_lock = threading.Lock()
_error_lock = threading.Lock()
_token_cache: dict[tuple[str, str, str], tuple[str, float]] = {}
_last_error: str | None = None
_logger = logging.getLogger("marathon.server.microsoft365")
Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]


# FUNC
class Microsoft365Error(Exception):
    """An OAuth failure with a message safe to show to administrators."""


def _timeout_error() -> Microsoft365Error:
    return Microsoft365Error(f"Zeitlimit von {request_timeout_s:g} s überschritten")


def _is_timeout(error: BaseException) -> bool:
    return isinstance(error, (socket.timeout, TimeoutError))


def _read_data() -> dict[str, str]:
    try:
        value = json.loads(server_config.microsoft365_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {key: item for key in ("client_secret", "refresh_token") if isinstance((item := value.get(key)), str)}


def _write_data(values: dict[str, str]) -> None:
    data_file = server_config.microsoft365_file
    data_file.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=data_file.parent,
            prefix=f".{data_file.name}.", delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            if os.name == "posix":
                os.fchmod(temporary_file.fileno(), 0o600)
            json.dump(values, temporary_file, ensure_ascii=False)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, data_file)
    except BaseException:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
        raise


def _update_data(key: str, value: str | None) -> None:
    with _file_lock:
        values = _read_data()
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
        _write_data(values)


def _update_data_bounded(key: str, value: str | None, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    remaining = deadline - time.monotonic()
    if remaining <= 0 or not _file_writer_lock.acquire(timeout=remaining):
        raise _timeout_error()
    completed = threading.Event()
    errors: list[BaseException] = []

    def write() -> None:
        try:
            _update_data(key, value)
        except BaseException as error:
            errors.append(error)
        finally:
            _file_writer_lock.release()
            completed.set()

    writer = threading.Thread(target=write, name="marathon-microsoft365-file", daemon=True)
    try:
        writer.start()
    except BaseException:
        _file_writer_lock.release()
        raise
    remaining = deadline - time.monotonic()
    if remaining <= 0 or not completed.wait(remaining):
        raise _timeout_error()
    if errors:
        raise errors[0]


def _warn_refresh_token_write(error: BaseException) -> None:
    error_type = type(error).__name__

    def log_warning() -> None:
        _logger.warning("Microsoft 365 Refresh-Token konnte nicht gespeichert werden (%s)", error_type)

    try:
        threading.Thread(target=log_warning, name="marathon-microsoft365-log", daemon=True).start()
    except Exception:
        pass


def _token_url(config: Microsoft365Config) -> str:
    tenant_id = quote(config.tenant_id, safe="")
    return f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"


def _safe_error_code(error: object, values: tuple[str, ...]) -> str:
    result = str(error)
    for value in values:
        if value:
            result = result.replace(value, "[geschützt]")
    return result


def safe_error_message(message: object, extra_values: tuple[str, ...] = ()) -> str:
    """Redact stored credentials, cached access tokens, and request secrets."""
    values = list(_read_data().values())
    with _cache_lock:
        values.extend(token for token, _expires_at in _token_cache.values())
    values.extend(extra_values)
    return _safe_error_code(message, tuple(values))


def _token_error(status: int, body: bytes, secrets_to_hide: tuple[str, ...]) -> Microsoft365Error:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        payload = {}
    error = payload.get("error") if isinstance(payload, dict) else None
    if error == "invalid_grant":
        message = "Microsoft 365: Verbindung abgelaufen – bitte unter Einstellungen → Mailversand neu verbinden"
    elif error in ("invalid_client", "unauthorized_client"):
        message = "Microsoft 365: Client-ID oder Client-Secret ungültig (Einstellungen → Mailversand)"
    else:
        detail = _safe_error_code(error, secrets_to_hide) if error else f"HTTP {status}"
        message = f"Microsoft 365: Anmeldung fehlgeschlagen ({detail})"
    return Microsoft365Error(message)


def _token_payload(
    config: Microsoft365Config,
    fields: dict[str, str],
    *,
    transport: Transport | None,
    timeout_s: float,
) -> tuple[int, dict[str, object], bytes]:
    if timeout_s <= 0:
        raise _timeout_error()
    body = urlencode(fields).encode("utf-8")
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    request_transport = http_request if transport is None else transport
    try:
        status, response_body = request_transport("POST", _token_url(config), headers, body, timeout_s)
    except Microsoft365Error:
        raise
    except (URLError, OSError, TimeoutError) as error:
        reason = error.reason if isinstance(error, URLError) else error
        if _is_timeout(reason):
            raise _timeout_error() from error
        raise Microsoft365Error(f"Microsoft 365 nicht erreichbar ({type(reason).__name__})") from error
    try:
        payload = json.loads(response_body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return status, payload, response_body


def _required_identity(id_token: object) -> str:
    if not isinstance(id_token, str):
        raise Microsoft365Error("Microsoft 365: Konto konnte nicht ermittelt werden")
    try:
        encoded_payload = id_token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(encoded_payload + "=" * (-len(encoded_payload) % 4)))
    except (IndexError, ValueError, UnicodeError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    for claim in ("preferred_username", "email"):
        account = payload.get(claim)
        if isinstance(account, str) and account.strip():
            return account.strip().casefold()
    raise Microsoft365Error("Microsoft 365: Konto konnte nicht ermittelt werden")


def _cache_key(config: Microsoft365Config) -> tuple[str, str, str]:
    return config.tenant_id, config.client_id, config.account


def _cached_token(config: Microsoft365Config) -> str | None:
    with _cache_lock:
        cached = _token_cache.get(_cache_key(config))
        if cached is None or cached[1] <= time.monotonic():
            _token_cache.pop(_cache_key(config), None)
            return None
        return cached[0]


def _store_access_token(config: Microsoft365Config, token: str, expires_in: object) -> None:
    try:
        lifetime = max(0.0, float(expires_in) - 60.0)
    except (TypeError, ValueError, OverflowError):
        lifetime = 0.0
    with _cache_lock:
        _token_cache[_cache_key(config)] = (token, time.monotonic() + lifetime)


def _token_failure(status: int, payload: dict[str, object], response_body: bytes, secrets_to_hide: tuple[str, ...]) -> None:
    if status < 200 or status >= 300 or payload.get("error"):
        raise _token_error(status, response_body, secrets_to_hide)
    if not isinstance(payload.get("access_token"), str) or not payload["access_token"]:
        raise Microsoft365Error(f"Microsoft 365: Anmeldung fehlgeschlagen (HTTP {status})")


def http_request(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout_s: float) -> tuple[int, bytes]:
    """Send one HTTPS request and return its status and response bytes."""
    if timeout_s <= 0:
        raise _timeout_error()
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout_s, context=ssl.create_default_context()) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()
    except URLError as error:
        if _is_timeout(error.reason):
            raise _timeout_error() from error
        raise Microsoft365Error(f"Microsoft 365 nicht erreichbar ({type(error.reason).__name__})") from error
    except OSError as error:
        if _is_timeout(error):
            raise _timeout_error() from error
        raise Microsoft365Error(f"Microsoft 365 nicht erreichbar ({type(error).__name__})") from error


def client_secret_is_set() -> bool:
    """Return whether the local Microsoft 365 client secret is available."""
    return bool(_read_data().get("client_secret"))


def refresh_token_is_set() -> bool:
    """Return whether the local Microsoft 365 refresh token is available."""
    return bool(_read_data().get("refresh_token"))


def write_client_secret(secret: str) -> None:
    """Atomically save the client secret while preserving the refresh token."""
    try:
        _update_data_bounded("client_secret", secret, request_timeout_s)
    except Exception as error:
        raise Microsoft365Error("Microsoft 365: Client-Secret konnte nicht gespeichert werden") from error


def clear_connection() -> None:
    """Remove the saved refresh token, retaining the client secret."""
    try:
        _update_data_bounded("refresh_token", None, request_timeout_s)
    finally:
        with _cache_lock:
            _token_cache.clear()
        set_last_error(None)


def new_pkce() -> tuple[str, str]:
    """Create a PKCE verifier and its URL-safe S256 challenge."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def authorize_url(config: Microsoft365Config, redirect_uri: str, state: str, code_challenge: str) -> str:
    """Build the Microsoft identity-platform authorization URL."""
    tenant_id = quote(config.tenant_id, safe="")
    parameters = {
        "client_id": config.client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": graph_scope,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize?{urlencode(parameters)}"


def exchange_code(
    config: Microsoft365Config,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    *,
    transport: Transport | None = None,
    timeout_s: float = request_timeout_s,
) -> str:
    """Exchange an authorization code, store tokens, and return its account."""
    started = time.monotonic()
    secret = _read_data().get("client_secret", "")
    sensitive = (secret, code, code_verifier)
    try:
        if not secret:
            raise Microsoft365Error("Microsoft 365: Client-Secret fehlt (Einstellungen → Mailversand)")
        status, payload, body = _token_payload(config, {
            "grant_type": "authorization_code", "client_id": config.client_id,
            "client_secret": secret, "code": code, "redirect_uri": redirect_uri,
            "code_verifier": code_verifier, "scope": graph_scope,
        }, transport=transport, timeout_s=timeout_s - (time.monotonic() - started))
        _token_failure(status, payload, body, sensitive + (
            payload.get("access_token", "") if isinstance(payload.get("access_token"), str) else "",
            payload.get("refresh_token", "") if isinstance(payload.get("refresh_token"), str) else "",
        ))
        account = _required_identity(payload.get("id_token"))
        refresh_token = payload.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token:
            raise Microsoft365Error(f"Microsoft 365: Anmeldung fehlgeschlagen (HTTP {status})")
        remaining = timeout_s - (time.monotonic() - started)
        try:
            _update_data_bounded("refresh_token", refresh_token, remaining)
        except Microsoft365Error:
            raise
        except OSError as error:
            raise Microsoft365Error(f"Microsoft 365: Anmeldung fehlgeschlagen (HTTP {status})") from error
        _store_access_token(Microsoft365Config(config.tenant_id, config.client_id, account), payload["access_token"], payload.get("expires_in", 0))
        set_last_error(None)
        return account
    except Microsoft365Error as error:
        set_last_error(str(error))
        raise


def access_token(
    config: Microsoft365Config,
    *,
    transport: Transport | None = None,
    timeout_s: float = request_timeout_s,
    force_refresh: bool = False,
) -> str:
    """Return a cached access token or refresh it within the supplied time budget."""
    started = time.monotonic()
    secret = _read_data().get("client_secret", "")
    refresh_token = _read_data().get("refresh_token", "")
    sensitive = (secret, refresh_token)
    try:
        if not secret:
            raise Microsoft365Error("Microsoft 365: Client-Secret fehlt (Einstellungen → Mailversand)")
        if not config.account or not refresh_token:
            raise Microsoft365Error("Microsoft 365: nicht verbunden (Einstellungen → Mailversand)")
        if not force_refresh:
            cached = _cached_token(config)
            if cached is not None:
                set_last_error(None)
                return cached
        remaining = timeout_s - (time.monotonic() - started)
        if remaining <= 0 or not _token_lock.acquire(timeout=remaining):
            raise _timeout_error()
        try:
            if not force_refresh:
                cached = _cached_token(config)
                if cached is not None:
                    set_last_error(None)
                    return cached
            secret = _read_data().get("client_secret", "")
            refresh_token = _read_data().get("refresh_token", "")
            sensitive = (secret, refresh_token)
            if not secret:
                raise Microsoft365Error("Microsoft 365: Client-Secret fehlt (Einstellungen → Mailversand)")
            if not refresh_token:
                raise Microsoft365Error("Microsoft 365: nicht verbunden (Einstellungen → Mailversand)")
            remaining = timeout_s - (time.monotonic() - started)
            if remaining <= 0:
                raise _timeout_error()
            status, payload, body = _token_payload(config, {
                "grant_type": "refresh_token", "client_id": config.client_id,
                "client_secret": secret, "refresh_token": refresh_token, "scope": graph_scope,
            }, transport=transport, timeout_s=remaining)
            secrets_to_hide = sensitive + tuple(
                value for value in (payload.get("access_token"), payload.get("refresh_token")) if isinstance(value, str)
            )
            _token_failure(status, payload, body, secrets_to_hide)
            token = payload["access_token"]
            rotated = payload.get("refresh_token")
            if isinstance(rotated, str) and rotated:
                remaining = timeout_s - (time.monotonic() - started)
                try:
                    _update_data_bounded("refresh_token", rotated, remaining)
                except Exception as error:
                    _warn_refresh_token_write(error)
            _store_access_token(config, token, payload.get("expires_in", 0))
            set_last_error(None)
            return token
        finally:
            _token_lock.release()
    except Microsoft365Error as error:
        set_last_error(str(error))
        raise


def refresh_now(config: Microsoft365Config, *, transport: Transport | None = None, timeout_s: float = request_timeout_s) -> None:
    """Force a token renewal and discard the resulting access token."""
    access_token(config, transport=transport, timeout_s=timeout_s, force_refresh=True)


def last_error() -> str | None:
    """Return the latest Microsoft 365 authentication or renewal error."""
    with _error_lock:
        return _last_error


def set_last_error(message: str | None) -> None:
    """Replace the latest Microsoft 365 error message."""
    global _last_error
    with _error_lock:
        _last_error = message
