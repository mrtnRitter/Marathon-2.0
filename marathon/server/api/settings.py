"""Application settings endpoints."""

# IMPORTS
import os
import socket
from threading import Event, Thread
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, StrictBool, StrictInt
from sqlalchemy.engine import Connection, Engine

from marathon.server.api import fs as fs_api
from marathon.server.api.deps import get_engine, require_admin
from marathon.server.config import email_error, normalize_email
from marathon.server import mail
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.settings_writes import (
    SettingsValidationError,
    _username_pattern,
    get_settings,
    get_smtp_config,
    get_share_credentials,
    save_settings,
    save_smtp_config,
)


class FileServerInput(BaseModel):
    """A file server supplied by the client."""

    name: str
    address: str
    username: str | None = None
    password: str | None = None


class FolderDialogInput(BaseModel):
    """Folder-dialog settings supplied by the client."""

    servers: list[FileServerInput]


class ProxyInput(BaseModel):
    """Proxy settings supplied by the client."""

    public_url: str
    builtin: StrictBool
    trusted_proxies: list[str]


class AuthInput(BaseModel):
    """Authentication settings supplied by the client."""

    allowed_domains: list[str]


class SettingsInput(BaseModel):
    """Settings supplied by the client."""

    folder_dialog: FolderDialogInput
    proxy: ProxyInput
    auth: AuthInput


class SmtpInput(BaseModel):
    """SMTP settings supplied by an administrator."""

    host: str
    port: StrictInt
    username: str
    encryption: str
    from_address: str
    from_name: str
    password: str | None = None


class SmtpTestInput(BaseModel):
    """Recipient address for an administrator's test email."""

    address: str


# CONFIG
router = APIRouter(tags=["settings"])
os_name = os.name
file_server_check_timeout_s = 10.0


# ROUTES
@router.get("/settings")
def read_settings(engine: Engine = Depends(get_engine)) -> dict:
    """Return the saved application settings."""
    with engine.connect() as connection:
        return get_settings(connection)


@router.put("/settings")
def put_settings(
    payload: SettingsInput,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Validate and save application settings."""
    try:
        with engine.begin() as connection:
            return save_settings(
                connection,
                [server.model_dump(exclude_unset=True) for server in payload.folder_dialog.servers],
                public_url=payload.proxy.public_url,
                builtin=payload.proxy.builtin,
                trusted_proxies=payload.proxy.trusted_proxies,
                allowed_domains=payload.auth.allowed_domains,
            )
    except SettingsValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class FileServerCheckInput(BaseModel):
    """Credentials and address for a temporary file-server check."""

    address: str
    username: str = ""
    password: str | None = None
    stored_address: str | None = None


@router.post("/settings/file-servers/check")
def check_file_server(
    payload: FileServerCheckInput,
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, bool | str]:
    """Check a file server without saving credentials or settings."""
    address = payload.address
    if (
        not address
        or len(address) > 255
        or any(character in "\\/" or character.isspace() for character in address)
    ):
        raise HTTPException(status_code=422, detail="Adresse ungültig")

    username = payload.username.strip()
    if username and (len(username) > 256 or not _username_pattern.fullmatch(username)):
        raise HTTPException(
            status_code=422,
            detail=f"Dateiserver {address}: Benutzername ungültig",
        )

    password = payload.password or ""
    if (
        payload.password is None
        and username
        and payload.stored_address
        and address.casefold() == payload.stored_address.casefold()
    ):
        with engine.connect() as connection:
            credentials = get_share_credentials(connection)
        password = credentials.get(payload.stored_address.casefold(), {}).get("password", "")

    stop_event = Event()
    completed = Event()
    deadline = monotonic() + file_server_check_timeout_s
    result: dict[str, bool | str] = {}

    def check() -> None:
        if stop_event.is_set():
            return
        try:
            if os_name == "nt":
                if username:
                    fs_api.ensure_login(
                        address,
                        username,
                        password,
                        timeout_s=10,
                        stop=stop_event,
                    )
                shares, _ = fs_api.list_host_shares(address)
                count = len(shares)
                detail = f"{count} Freigabe" if count == 1 else f"{count} Freigaben"
            else:
                with socket.create_connection(
                    (address, 445), timeout=file_server_check_timeout_s
                ):
                    pass
                detail = "Netzwerk erreichbar"
            checked: dict[str, bool | str] = {"reachable": True, "detail": detail}
        except Exception as error:
            detail = str(error).strip() or "Rechner antwortet nicht"
            if password:
                detail = detail.replace(password, "[redacted]")
            checked = {"reachable": False, "detail": detail}

        finished_at = monotonic()
        if not stop_event.is_set() and finished_at <= deadline:
            result.update(checked)
            completed.set()

    try:
        Thread(target=check, name="marathon-file-server-check", daemon=True).start()
    except (RuntimeError, OSError):
        stop_event.set()
        return {"reachable": False, "detail": "Rechner antwortet nicht"}

    shutdown_event = request.app.state.shutdown_event
    while True:
        if shutdown_event.is_set():
            stop_event.set()
            return {"reachable": False, "detail": "Rechner antwortet nicht"}
        remaining = deadline - monotonic()
        if remaining <= 0:
            stop_event.set()
            return {"reachable": False, "detail": "Rechner antwortet nicht"}
        if completed.wait(min(remaining, 0.05)):
            return result


@router.get("/settings/smtp")
def read_smtp_settings(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Return saved SMTP settings without exposing the password."""
    with engine.connect() as connection:
        config = get_smtp_config(connection)
    return {
        "host": config.host,
        "port": config.port,
        "username": config.username,
        "encryption": config.encryption,
        "from_address": config.from_address,
        "from_name": config.from_name,
        "password_set": mail.smtp_password_is_set(),
    }


@router.put("/settings/smtp")
def put_smtp_settings(
    payload: SmtpInput,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Validate and persist SMTP settings and an optional local password."""
    try:
        with engine.begin() as connection:
            config = save_smtp_config(
                connection,
                host=payload.host,
                port=payload.port,
                username=payload.username,
                encryption=payload.encryption,
                from_address=payload.from_address,
                from_name=payload.from_name,
            )
            if payload.username.strip() and not payload.password and not mail.smtp_password_is_set():
                raise SettingsValidationError(
                    "Mailversand: Passwort fehlt für den Benutzernamen"
                )
            if payload.password:
                if "\n" in payload.password or "\r" in payload.password:
                    raise SettingsValidationError(
                        "Mailversand: Passwort darf keinen Zeilenumbruch enthalten"
                    )
                if len(payload.password) > 1024:
                    raise SettingsValidationError(
                        "Mailversand: Passwort ist zu lang (max. 1024 Zeichen)"
                    )
                try:
                    mail.write_smtp_password(payload.password)
                except OSError as error:
                    raise HTTPException(
                        status_code=500,
                        detail="Mailversand: Passwort konnte nicht gespeichert werden",
                    ) from error
    except SettingsValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return {
        "host": config.host,
        "port": config.port,
        "username": config.username,
        "encryption": config.encryption,
        "from_address": config.from_address,
        "from_name": config.from_name,
        "password_set": mail.smtp_password_is_set(),
    }


@router.post("/settings/smtp/test")
def send_smtp_test_mail(
    payload: SmtpTestInput,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Send a test email using the saved SMTP settings."""
    try:
        address = normalize_email(payload.address)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=email_error) from error

    with engine.connect() as connection:
        config = get_smtp_config(connection)
    if not config.configured:
        raise HTTPException(status_code=409, detail=mail.not_configured_error)

    try:
        mail.send_mail(config, address, mail.test_mail_subject, mail.test_mail_body)
    except mail.MailError as error:
        raise HTTPException(status_code=502, detail=f"Testmail nicht gesendet: {error}") from error
    return {"detail": f"Testmail an {address} gesendet"}
