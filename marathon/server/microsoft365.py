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
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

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
@dataclass(frozen=True)
class CertificateInfo:
    """Public certificate fingerprint and its UTC expiration time."""

    thumbprint: str
    expires_at: datetime


certificate_slots = ("active", "pending")
_data_keys = ("certificate", "private_key", "pending_certificate", "pending_private_key", "refresh_token")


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
    return {key: item for key in _data_keys if isinstance((item := value.get(key)), str)}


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


def _merge_values(values: dict[str, str], changes: dict[str, str | None]) -> None:
    for key, value in changes.items():
        if key not in _data_keys:
            continue
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value


def _update_values(changes: dict[str, str | None]) -> None:
    with _file_lock:
        values = _read_data()
        _merge_values(values, changes)
        _write_data(values)


def _run_file_operation_bounded(operation: Callable[[], object], timeout_s: float) -> object:
    deadline = time.monotonic() + timeout_s
    remaining = deadline - time.monotonic()
    if remaining <= 0 or not _file_writer_lock.acquire(timeout=remaining):
        raise _timeout_error()
    completed = threading.Event()
    results: list[object] = []
    errors: list[BaseException] = []

    def write() -> None:
        try:
            results.append(operation())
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
    return results[0]


def _update_values_bounded(changes: dict[str, str | None], timeout_s: float) -> None:
    _run_file_operation_bounded(lambda: _update_values(changes), timeout_s)


def _update_data_bounded(key: str, value: str | None, timeout_s: float) -> None:
    _update_values_bounded({key: value}, timeout_s)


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
        message = "Microsoft 365: Client-ID oder Zertifikat ungültig (Einstellungen → Mailversand)"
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


def _validate_certificate_slot(slot: str) -> None:
    if slot not in certificate_slots:
        raise ValueError("Microsoft 365: slot muss active oder pending sein")


def _certificate_pair(data: dict[str, str], slot: str) -> tuple[x509.Certificate, rsa.RSAPrivateKey] | None:
    certificate = data.get("certificate" if slot == "active" else "pending_certificate")
    private_key = data.get("private_key" if slot == "active" else "pending_private_key")
    if not certificate or not private_key:
        return None
    try:
        parsed_certificate = x509.load_pem_x509_certificate(certificate.encode("ascii"))
        parsed_key = serialization.load_pem_private_key(private_key.encode("ascii"), password=None)
        public_key = parsed_certificate.public_key()
        if not isinstance(public_key, rsa.RSAPublicKey) or not isinstance(parsed_key, rsa.RSAPrivateKey):
            return None
        encoding = serialization.Encoding.DER
        format = serialization.PublicFormat.SubjectPublicKeyInfo
        if public_key.public_bytes(encoding, format) != parsed_key.public_key().public_bytes(encoding, format):
            return None
    except (ValueError, TypeError, UnicodeError, UnsupportedAlgorithm):
        return None
    return parsed_certificate, parsed_key


def _certificate_info(data: dict[str, str], slot: str) -> CertificateInfo | None:
    pair = _certificate_pair(data, slot)
    if pair is None:
        return None
    certificate, _private_key = pair
    expires_at = getattr(certificate, "not_valid_after_utc", None)
    if expires_at is None:
        expires_at = certificate.not_valid_after.replace(tzinfo=timezone.utc)
    expires_at = expires_at.astimezone(timezone.utc).replace(microsecond=0)
    der = certificate.public_bytes(serialization.Encoding.DER)
    return CertificateInfo(hashlib.sha1(der).hexdigest().upper(), expires_at)


def _certificate_error(data: dict[str, str], *, now: datetime | None = None) -> Microsoft365Error | None:
    info = _certificate_info(data, "active")
    if info is None:
        return Microsoft365Error("Microsoft 365: Zertifikat fehlt (Einstellungen → Mailversand)")
    current = now or datetime.now(timezone.utc)
    if info.expires_at <= current.astimezone(timezone.utc):
        return Microsoft365Error("Microsoft 365: Zertifikat abgelaufen (Einstellungen → Mailversand)")
    return None


def _certificate_validity_start(now: datetime | None) -> datetime:
    current = datetime.now(timezone.utc) if now is None else now
    if current.tzinfo is None or current.utcoffset() is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).replace(microsecond=0)


def _certificate_expiry(start: datetime, years: int) -> datetime:
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        return start.replace(year=start.year + years, day=28)


def _write_certificate_pair(certificate_pem: str, private_key_pem: str, timeout_s: float) -> str:
    def write_generated() -> str:
        with _file_lock:
            values = _read_data()
            slot = "active" if _certificate_pair(values, "active") is None else "pending"
            prefix = "" if slot == "active" else "pending_"
            _merge_values(values, {f"{prefix}certificate": certificate_pem, f"{prefix}private_key": private_key_pem})
            _write_data(values)
            return slot
    return _run_file_operation_bounded(write_generated, timeout_s)


def generate_certificate(years: int, *, now: datetime | None = None) -> str:
    """Create a self-signed certificate in the active or pending slot."""
    if not isinstance(years, int) or isinstance(years, bool) or years not in (1, 2, 3):
        raise ValueError("Microsoft 365: Laufzeit muss 1, 2 oder 3 Jahre sein")
    starts_at = _certificate_validity_start(now)
    expires_at = _certificate_expiry(starts_at, years)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Marathon Microsoft 365")])
    certificate = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .public_key(private_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(starts_at).not_valid_after(expires_at).sign(private_key, hashes.SHA256())
    )
    certificate_pem = certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")
    private_key_pem = private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ).decode("ascii")
    try:
        return _write_certificate_pair(certificate_pem, private_key_pem, request_timeout_s)
    except Exception as error:
        raise Microsoft365Error("Microsoft 365: Zertifikat konnte nicht gespeichert werden") from error


def activate_pending_certificate() -> bool:
    """Make the valid pending certificate active without changing tokens."""
    def activate() -> bool:
        with _file_lock:
            values = _read_data()
            if _certificate_pair(values, "pending") is None:
                return False
            changes = {
                "certificate": values["pending_certificate"], "private_key": values["pending_private_key"],
                "pending_certificate": None, "pending_private_key": None,
            }
            _merge_values(values, changes)
            _write_data(values)
            return True
    try:
        return _run_file_operation_bounded(activate, request_timeout_s)
    except Exception as error:
        raise Microsoft365Error("Microsoft 365: Zertifikat konnte nicht gespeichert werden") from error


def delete_certificate(slot: str = "active") -> bool:
    """Delete both stored values for a certificate slot within the file time limit."""
    _validate_certificate_slot(slot)
    prefix = "" if slot == "active" else "pending_"
    certificate_key = f"{prefix}certificate"
    private_key = f"{prefix}private_key"

    def delete() -> bool:
        with _file_lock:
            values = _read_data()
            if certificate_key not in values and private_key not in values:
                return False
            _merge_values(values, {certificate_key: None, private_key: None})
            _write_data(values)
            return True

    try:
        return bool(_run_file_operation_bounded(delete, request_timeout_s))
    except Exception as error:
        raise Microsoft365Error("Microsoft 365: Zertifikat konnte nicht gelöscht werden") from error


def certificate_info(slot: str = "active") -> CertificateInfo | None:
    """Return a certificate fingerprint and UTC expiry when its key is present."""
    _validate_certificate_slot(slot)
    return _certificate_info(_read_data(), slot)


def certificate_pem(slot: str = "active") -> str | None:
    """Return only the public certificate PEM for a readable certificate pair."""
    _validate_certificate_slot(slot)
    data = _read_data()
    if _certificate_pair(data, slot) is None:
        return None
    return data["certificate" if slot == "active" else "pending_certificate"]


def certificate_is_set() -> bool:
    """Return whether a readable active certificate has its matching private key."""
    return certificate_info("active") is not None


def _client_assertion(config: Microsoft365Config, *, now: float | None = None) -> str:
    """Create a short-lived PS256 client assertion for the active certificate."""
    current = int(time.time() if now is None else now)
    data = _read_data()
    certificate_error = _certificate_error(data, now=datetime.fromtimestamp(current, timezone.utc))
    if certificate_error is not None:
        raise certificate_error
    pair = _certificate_pair(data, "active")
    if pair is None:
        raise Microsoft365Error("Microsoft 365: Zertifikat fehlt (Einstellungen → Mailversand)")
    certificate, private_key = pair
    der = certificate.public_bytes(serialization.Encoding.DER)
    header = {
        "alg": "PS256", "typ": "JWT",
        "x5t#S256": base64.urlsafe_b64encode(hashlib.sha256(der).digest()).decode("ascii").rstrip("="),
    }
    payload = {
        "aud": _token_url(config), "iss": config.client_id, "sub": config.client_id,
        "jti": str(uuid.uuid4()), "iat": current, "nbf": current, "exp": current + 600,
    }
    def encode(value: dict[str, object]) -> str:
        compact = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return base64.urlsafe_b64encode(compact).decode("ascii").rstrip("=")
    signing_input = f"{encode(header)}.{encode(payload)}"
    signature = private_key.sign(
        signing_input.encode("ascii"), padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256(),
    )
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).decode('ascii').rstrip('=')}"


def refresh_token_is_set() -> bool:
    """Return whether the local Microsoft 365 refresh token is available."""
    return bool(_read_data().get("refresh_token"))


def clear_connection() -> None:
    """Remove the saved refresh token while retaining certificates."""
    try:
        _update_values_bounded({"refresh_token": None}, request_timeout_s)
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
    try:
        data = _read_data()
        certificate_error = _certificate_error(data)
        if certificate_error is not None:
            raise certificate_error
        assertion = _client_assertion(config)
        sensitive = (assertion, code, code_verifier)
        status, payload, body = _token_payload(config, {
            "grant_type": "authorization_code", "client_id": config.client_id,
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": assertion, "code": code, "redirect_uri": redirect_uri,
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
            _update_values_bounded({"refresh_token": refresh_token}, remaining)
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
    data = _read_data()
    refresh_token = data.get("refresh_token", "")
    sensitive = (refresh_token,)
    try:
        certificate_error = _certificate_error(data)
        if certificate_error is not None:
            raise certificate_error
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
            data = _read_data()
            refresh_token = data.get("refresh_token", "")
            sensitive = (refresh_token,)
            certificate_error = _certificate_error(data)
            if certificate_error is not None:
                raise certificate_error
            if not refresh_token:
                raise Microsoft365Error("Microsoft 365: nicht verbunden (Einstellungen → Mailversand)")
            assertion = _client_assertion(config)
            sensitive = (assertion, refresh_token)
            remaining = timeout_s - (time.monotonic() - started)
            if remaining <= 0:
                raise _timeout_error()
            status, payload, body = _token_payload(config, {
                "grant_type": "refresh_token", "client_id": config.client_id,
                "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                "client_assertion": assertion, "refresh_token": refresh_token, "scope": graph_scope,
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
                    _update_values_bounded({"refresh_token": rotated}, remaining)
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
