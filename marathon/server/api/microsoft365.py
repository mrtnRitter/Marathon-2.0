"""Microsoft 365 connection and mail-method settings endpoints."""

# IMPORTS
from html import escape
import secrets
from threading import Lock
from datetime import datetime, timedelta, timezone
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, StrictInt
from sqlalchemy.engine import Engine

from marathon.server import microsoft365
from marathon.server.api.deps import current_user, get_engine, require_admin
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.settings_writes import (
    SettingsValidationError,
    get_mail_method,
    get_microsoft365_config,
    get_proxy_config,
    save_mail_method,
    save_microsoft365_config,
    set_microsoft365_account,
)

# CONFIG
router = APIRouter(tags=["settings"])
_state_ttl_s = 600.0
_max_pending_states = 20
_pending_lock = Lock()
_pending_states: dict[str, tuple[str, str, str, str, float]] = {}


# MODELS
class MailMethodInput(BaseModel):
    """Mail delivery method supplied by an administrator."""

    method: str


class Microsoft365Input(BaseModel):
    """Microsoft 365 application settings supplied by an administrator."""

    tenant_id: str
    client_id: str


class CertificateInput(BaseModel):
    """Certificate lifetime supplied by an administrator."""

    years: StrictInt


# FUNC
def _redirect_uri(public_url: str) -> str:
    """Build the public OAuth callback URI from the proxy URL."""
    return f"{public_url}/api/v1/settings/microsoft365/callback"


def _html_page(message: str, status_code: int, *, close_window: bool = False) -> HTMLResponse:
    """Return a safe, non-cacheable Microsoft 365 popup page."""
    script = "<script>window.close()</script>" if close_window else ""
    content = (
        "<!doctype html><html lang=\"de\"><head><meta charset=\"utf-8\">"
        "<title>Marathon – Microsoft 365</title></head><body>"
        f"<h1>Marathon – Microsoft 365</h1><p>{escape(message)}</p>{script}</body></html>"
    )
    return HTMLResponse(
        content,
        status_code=status_code,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def _discard_expired_states(now: float) -> None:
    expired = [state for state, item in _pending_states.items() if now - item[4] >= _state_ttl_s]
    for state in expired:
        _pending_states.pop(state, None)


def _new_state(user_id: str, verifier: str, tenant_id: str, client_id: str) -> str:
    now = monotonic()
    with _pending_lock:
        _discard_expired_states(now)
        state = secrets.token_urlsafe(32)
        _pending_states[state] = (user_id, verifier, tenant_id, client_id, now)
        while len(_pending_states) > _max_pending_states:
            _pending_states.pop(next(iter(_pending_states)))
    return state


def _consume_state(state: str | None) -> tuple[str, str, str, str, float] | None:
    now = monotonic()
    with _pending_lock:
        _discard_expired_states(now)
        return _pending_states.pop(state, None) if state is not None else None


def _certificate_payload(slot: str) -> dict[str, str] | None:
    info = microsoft365.certificate_info(slot)
    if info is None:
        return None
    return {
        "thumbprint": info.thumbprint,
        "expires_at": info.expires_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _settings_payload(engine: Engine) -> dict[str, object]:
    with engine.connect() as connection:
        config = get_microsoft365_config(connection)
        public_url = get_proxy_config(connection).public_url
    return {
        "tenant_id": config.tenant_id,
        "client_id": config.client_id,
        "redirect_uri": _redirect_uri(public_url),
        "account": config.account,
        "connected": bool(config.account) and microsoft365.refresh_token_is_set(),
        "error": microsoft365.last_error(),
        "certificate": _certificate_payload("active"),
        "pending_certificate": _certificate_payload("pending"),
    }


# ROUTES
@router.get("/settings/mail")
def read_mail_method(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Return the selected mail delivery method."""
    with engine.connect() as connection:
        return {"method": get_mail_method(connection)}


@router.put("/settings/mail")
def put_mail_method(
    payload: MailMethodInput,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Validate and save the selected mail delivery method."""
    try:
        with engine.begin() as connection:
            method = save_mail_method(connection, payload.method)
    except SettingsValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"method": method}


@router.get("/settings/microsoft365")
def read_microsoft365_settings(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, object]:
    """Return Microsoft 365 settings without exposing local credentials."""
    return _settings_payload(engine)


@router.put("/settings/microsoft365")
def put_microsoft365_settings(
    payload: Microsoft365Input,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, object]:
    """Validate and save Microsoft 365 tenant and application settings."""
    try:
        with engine.begin() as connection:
            _, changed = save_microsoft365_config(
                connection, tenant_id=payload.tenant_id, client_id=payload.client_id
            )
    except SettingsValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if changed:
        microsoft365.clear_connection()
    return _settings_payload(engine)


@router.get("/settings/microsoft365/connect")
def connect_microsoft365(
    admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Start a bounded, one-time Microsoft 365 authorization flow."""
    with engine.connect() as connection:
        config = get_microsoft365_config(connection)
        redirect_uri = _redirect_uri(get_proxy_config(connection).public_url)
    if not config.tenant_id or not config.client_id or not microsoft365.certificate_is_set():
        return _html_page(
            "Microsoft 365: Tenant-ID, Client-ID und Zertifikat zuerst einrichten", 409
        )
    verifier, challenge = microsoft365.new_pkce()
    state = _new_state(admin.id, verifier, config.tenant_id, config.client_id)
    return RedirectResponse(
        microsoft365.authorize_url(config, redirect_uri, state, challenge),
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/settings/microsoft365/callback")
def microsoft365_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> HTMLResponse:
    """Consume the OAuth state and finish or report the authorization flow."""
    pending = _consume_state(state)
    if pending is None:
        return _html_page("Microsoft 365: Anmeldung abgelaufen – bitte erneut verbinden", 400)
    user_id, verifier, tenant_id, client_id, _created = pending
    with engine.connect() as connection:
        config = get_microsoft365_config(connection)
        redirect_uri = _redirect_uri(get_proxy_config(connection).public_url)
    if (
        user_id != admin.id
        or tenant_id != config.tenant_id
        or client_id != config.client_id
    ):
        return _html_page("Microsoft 365: Anmeldung abgelaufen – bitte erneut verbinden", 400)
    if error is not None:
        safe_error = microsoft365.safe_error_message(error, (code or "", verifier, state or ""))
        return _html_page(f"Microsoft 365: Anmeldung abgebrochen ({safe_error})", 400)
    if not code:
        return _html_page("Microsoft 365: Anmeldung abgelaufen – bitte erneut verbinden", 400)
    try:
        account = microsoft365.exchange_code(config, code, redirect_uri, verifier)
    except microsoft365.Microsoft365Error as failure:
        return _html_page(str(failure), 502)
    with engine.begin() as connection:
        current = get_microsoft365_config(connection)
        if current.tenant_id != tenant_id or current.client_id != client_id:
            microsoft365.clear_connection()
            return _html_page("Microsoft 365: Anmeldung abgelaufen – bitte erneut verbinden", 400)
        set_microsoft365_account(connection, account)
    return _html_page(
        f"Verbunden als {account}. Du kannst dieses Fenster schließen.", 200, close_window=True
    )


@router.delete("/settings/microsoft365/connection", status_code=204)
def disconnect_microsoft365(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Disconnect the Microsoft 365 account while retaining its certificates."""
    with engine.begin() as connection:
        set_microsoft365_account(connection, "")
    microsoft365.clear_connection()
    return Response(status_code=204)


@router.post("/settings/microsoft365/certificate")
def create_microsoft365_certificate(
    payload: CertificateInput,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, object]:
    """Generate an active or pending Microsoft 365 certificate."""
    try:
        microsoft365.generate_certificate(payload.years)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except microsoft365.Microsoft365Error as error:
        raise HTTPException(
            status_code=500,
            detail="Microsoft 365: Zertifikat konnte nicht gespeichert werden",
        ) from error
    return _settings_payload(engine)


@router.post("/settings/microsoft365/certificate/activate")
def activate_microsoft365_certificate(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, object]:
    """Activate the pending Microsoft 365 certificate."""
    try:
        activated = microsoft365.activate_pending_certificate()
    except microsoft365.Microsoft365Error as error:
        raise HTTPException(
            status_code=500,
            detail="Microsoft 365: Zertifikat konnte nicht gespeichert werden",
        ) from error
    if not activated:
        raise HTTPException(status_code=409, detail="Microsoft 365: kein neues Zertifikat vorhanden")
    return _settings_payload(engine)


@router.delete("/settings/microsoft365/certificate")
def delete_microsoft365_certificate(
    slot: str = "active",
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, object]:
    """Delete the selected Microsoft 365 certificate slot."""
    try:
        deleted = microsoft365.delete_certificate(slot)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except microsoft365.Microsoft365Error as error:
        raise HTTPException(
            status_code=500,
            detail="Microsoft 365: Zertifikat konnte nicht gelöscht werden",
        ) from error
    if not deleted:
        raise HTTPException(status_code=404, detail="Microsoft 365: kein Zertifikat vorhanden")
    return _settings_payload(engine)


@router.get("/settings/microsoft365/certificate")
def download_microsoft365_certificate(
    slot: str = "active",
    _admin: AuthUser = Depends(require_admin),
) -> Response:
    """Download the public certificate for the selected slot."""
    try:
        info = microsoft365.certificate_info(slot)
        certificate = microsoft365.certificate_pem(slot)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if info is None or certificate is None:
        raise HTTPException(status_code=404, detail="Microsoft 365: kein Zertifikat vorhanden")
    filename_date = info.expires_at.astimezone(timezone.utc).strftime("%Y%m%d")
    return Response(
        content=certificate,
        media_type="application/x-pem-file",
        headers={
            "Content-Disposition": f'attachment; filename="marathon-microsoft365-{filename_date}.cer"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/notices")
def read_notices(
    _user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, str | None]:
    """Return a certificate-expiry notice for signed-in mail users."""
    with engine.connect() as connection:
        mail_method = get_mail_method(connection)
    info = microsoft365.certificate_info("active") if mail_method == "microsoft365" else None
    expires_at = None
    if info is not None and info.expires_at - datetime.now(timezone.utc) <= timedelta(days=30):
        expires_at = info.expires_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"mail_certificate_expires_at": expires_at}
