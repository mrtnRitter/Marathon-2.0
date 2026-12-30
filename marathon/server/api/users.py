"""Administrator user-management endpoints."""

import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine

from marathon.server import mail, mail_templates
from marathon.server.api.deps import current_user, get_engine, require_admin
from marathon.server.auth import codes
from marathon.server.auth.names import name_error, normalize_name
from marathon.server.auth.sessions import AuthUser
from marathon.server.config import email_error, normalize_email
from marathon.server.db import settings_writes, user_writes


router = APIRouter(tags=["users"])


class UserUpdateInput(BaseModel):
    role: Literal["user", "admin"] | None = None
    name: str | None = None
    email: str | None = None


class UserInvitationsInput(BaseModel):
    emails: str


def _raise_user_error(error: Exception) -> None:
    if isinstance(error, user_writes.UserNotFound):
        raise HTTPException(status_code=404, detail="Nutzer nicht gefunden") from error
    if isinstance(error, user_writes.SessionNotFound):
        raise HTTPException(status_code=404, detail="Sitzung nicht gefunden") from error
    if isinstance(error, user_writes.UserProtected):
        raise HTTPException(status_code=409, detail="Das Konto „Server“ lässt sich nicht löschen") from error
    if isinstance(error, user_writes.ServerAccountFieldsConflict):
        raise HTTPException(
            status_code=409, detail="Beim Konto „Server“ lässt sich nur die E-Mail-Adresse ändern"
        ) from error
    if isinstance(error, user_writes.TestDummyProtected):
        raise HTTPException(status_code=409, detail="Das Konto „Test-Dummy“ lässt sich nicht ändern") from error
    if isinstance(error, user_writes.EmailDomainNotAllowed):
        raise HTTPException(
            status_code=422,
            detail="E-Mail-Adresse: Domain ist nicht freigegeben (Einstellungen → Anmeldung)",
        ) from error
    if isinstance(error, user_writes.EmailTaken):
        raise HTTPException(status_code=409, detail="Diese E-Mail-Adresse gehört schon zu einem Konto") from error
    if isinstance(error, user_writes.UserShareConflict):
        raise HTTPException(status_code=409, detail="Die Freigaben werden gerade geändert. Versuche es erneut.") from error
    raise error


@router.post("/users/invitations")
def create_user_invitations(
    payload: UserInvitationsInput,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, list[str]]:
    """Queue invitations for valid addresses that do not already have accounts."""
    raw_addresses = [address for address in re.split(r"[;,\s]+", payload.emails) if address]
    addresses: list[str] = []
    invalid: list[str] = []
    for address in raw_addresses:
        try:
            normalized = normalize_email(address)
        except ValueError:
            invalid.append(address)
            continue
        if normalized not in addresses:
            addresses.append(normalized)

    if not addresses and not invalid:
        raise HTTPException(status_code=422, detail="Einladen: mindestens eine Adresse eintragen")
    if len(addresses) + len(invalid) > 50:
        raise HTTPException(status_code=422, detail="Einladen: höchstens 50 Adressen auf einmal")
    if invalid:
        raise HTTPException(status_code=422, detail=f"Einladen: ungültige Adresse {', '.join(invalid)}")

    with engine.connect() as connection:
        allowed_domains = codes.get_allowed_domains(connection)
        not_allowed = [
            address for address in addresses if address.rsplit("@", 1)[1] not in allowed_domains
        ]
        if not_allowed:
            raise HTTPException(
                status_code=422,
                detail=f"Einladen: Domain nicht freigegeben bei {', '.join(not_allowed)}",
            )

        existing_addresses = set(
            connection.execute(
                text("SELECT email FROM users WHERE email IN :emails").bindparams(
                    bindparam("emails", expanding=True)
                ),
                {"emails": addresses},
            ).scalars()
        )
        existing = [address for address in addresses if address in existing_addresses]
        invited = [address for address in addresses if address not in existing_addresses]
        settings = None
        public_url = None
        if invited:
            settings = settings_writes.get_mail_settings(connection)
            if not settings.configured:
                raise HTTPException(status_code=409, detail=mail.not_configured_error)
            public_url = settings_writes.get_proxy_config(connection).public_url

    if invited:
        inviter_name = (
            None
            if admin.id == codes.emergency_user_id or not admin.display_name.strip()
            else admin.display_name
        )
        for address in invited:
            link = f"{public_url.rstrip('/')}/login?email={quote(address, safe='')}"
            content = mail_templates.invitation_mail(inviter_name, address, link)
            request.app.state.mail_sender.submit(settings, address, content)

    return {"invited": invited, "existing": existing}


@router.get("/users")
def get_users(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> list[dict]:
    """Return all users with administrative metadata."""
    with engine.connect() as connection:
        return user_writes.list_users(connection)


@router.get("/users/directory")
def get_user_directory(
    _user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> list[dict]:
    """Return the minimal directory for the signed-in user."""
    with engine.connect() as connection:
        return user_writes.list_user_directory(connection)


@router.put("/users/{user_id}")
def put_user(
    user_id: str,
    payload: UserUpdateInput,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Update a user's name, email, or role and return the complete record."""
    if user_id == codes.emergency_user_id:
        try:
            with engine.begin() as connection:
                if user_writes.get_user(connection, user_id) is None:
                    raise user_writes.UserNotFound
                if {"role", "name"} & payload.model_fields_set:
                    raise user_writes.ServerAccountFieldsConflict
                if "email" not in payload.model_fields_set or payload.email is None:
                    raise HTTPException(status_code=422, detail="Keine Änderung angegeben")
                raw_email = payload.email
                if not raw_email.strip():
                    email = ""
                else:
                    try:
                        email = normalize_email(raw_email)
                    except ValueError as error:
                        raise HTTPException(status_code=422, detail=email_error) from error
                current_email = user_writes.server_email(connection)
                if email and email != current_email:
                    domain = email.rsplit("@", 1)[1]
                    if domain not in codes.get_allowed_domains(connection):
                        raise user_writes.EmailDomainNotAllowed
                user_writes.set_server_email(connection, email)
                return user_writes.get_user(connection, user_id)
        except (
            user_writes.UserNotFound,
            user_writes.ServerAccountFieldsConflict,
            user_writes.EmailDomainNotAllowed,
        ) as error:
            _raise_user_error(error)

    if _admin.id == user_id and _admin.role == "admin" and payload.role == "user":
        raise HTTPException(
            status_code=409,
            detail="Deine eigene Admin-Rolle kann nur ein anderer Admin oder das Konto „Server“ ändern",
        )
    if payload.role is None and payload.name is None and payload.email is None:
        raise HTTPException(status_code=422, detail="Keine Änderung angegeben")

    try:
        name = normalize_name(payload.name) if payload.name is not None else None
    except ValueError as error:
        raise HTTPException(status_code=422, detail=name_error) from error
    try:
        email = normalize_email(payload.email) if payload.email is not None else None
    except ValueError as error:
        raise HTTPException(status_code=422, detail=email_error) from error

    try:
        with engine.begin() as connection:
            return user_writes.update_user(
                connection, user_id, role=payload.role, name=name, email=email
            )
    except (
        user_writes.UserNotFound,
        user_writes.UserProtected,
        user_writes.ServerAccountFieldsConflict,
        user_writes.TestDummyProtected,
        user_writes.EmailDomainNotAllowed,
        user_writes.EmailTaken,
    ) as error:
        _raise_user_error(error)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(
    user_id: str,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Delete a user, rejecting self-deletion and protected administrators."""
    if _admin.id == user_id:
        raise HTTPException(status_code=409, detail="Du kannst Dein eigenes Konto nicht löschen")
    try:
        with engine.begin() as connection:
            user_writes.delete_user(connection, user_id)
    except (user_writes.UserNotFound, user_writes.UserProtected, user_writes.UserShareConflict) as error:
        _raise_user_error(error)
    return Response(status_code=204)


@router.delete("/users/{user_id}/lock", status_code=204)
def delete_user_lock(
    user_id: str,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Clear the user login lock and failed-code history."""
    with engine.begin() as connection:
        if not user_writes.unlock_user(connection, user_id):
            raise HTTPException(status_code=404, detail="Nutzer nicht gefunden")
    return Response(status_code=204)


@router.get("/users/{user_id}/sessions")
def get_user_sessions(
    user_id: str,
    admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> list[dict]:
    """List active sessions and mark the caller session."""
    try:
        with engine.connect() as connection:
            return user_writes.list_user_sessions(connection, user_id, admin.session_id)
    except user_writes.UserNotFound as error:
        _raise_user_error(error)


@router.delete("/users/{user_id}/sessions/{session_id}", status_code=204)
def delete_user_session(
    user_id: str,
    session_id: str,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Revoke one of the user sessions."""
    try:
        with engine.begin() as connection:
            user_writes.revoke_user_session(connection, user_id, session_id)
    except (user_writes.UserNotFound, user_writes.SessionNotFound) as error:
        _raise_user_error(error)
    return Response(status_code=204)


@router.delete("/users/{user_id}/sessions", status_code=204)
def delete_user_sessions(
    user_id: str,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Revoke all sessions belonging to the user."""
    try:
        with engine.begin() as connection:
            user_writes.revoke_user_sessions(connection, user_id)
    except user_writes.UserNotFound as error:
        _raise_user_error(error)
    return Response(status_code=204)
