"""Hashed presence tokens and browser sessions for local workers."""

# IMPORTS
import secrets
from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.server.db.queries import get_worker
from marathon.server.worker_auth import hash_token


# CONFIG
presence_ttl_s = 300
local_link_ttl_s = 60
local_cookie = "marathon_local_worker"
presence_header = "X-Marathon-Worker-Presence"


# FUNC
def _clean_expired_tokens(connection: Connection, now: datetime) -> None:
    """Remove ephemeral tokens expired for more than one day."""
    connection.execute(
        text("DELETE FROM worker_ephemeral_tokens WHERE expires_at < :cutoff"),
        {"cutoff": now - timedelta(days=1)},
    )


def create_presence_token(connection: Connection, worker_id: str, now: datetime) -> tuple[str, datetime]:
    """Create a reusable, short-lived presence token stored only as a hash."""
    _clean_expired_tokens(connection, now)
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=presence_ttl_s)
    connection.execute(
        text(
            "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
            "VALUES (:token_hash, :worker_id, 'presence', :expires_at)"
        ),
        {"token_hash": hash_token(token), "worker_id": worker_id, "expires_at": expires_at},
    )
    return token, expires_at


def create_local_link(connection: Connection, worker_id: str, now: datetime) -> str:
    """Create a hashed, one-time local browser link token."""
    _clean_expired_tokens(connection, now)
    token = secrets.token_urlsafe(32)
    connection.execute(
        text(
            "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
            "VALUES (:token_hash, :worker_id, 'local_link', :expires_at)"
        ),
        {
            "token_hash": hash_token(token),
            "worker_id": worker_id,
            "expires_at": now + timedelta(seconds=local_link_ttl_s),
        },
    )
    return token


def exchange_local_link(
    connection: Connection, token: str, now: datetime, session_hours: int
) -> tuple[str, str] | None:
    """Consume a local link once and create a reusable hashed session."""
    worker_id = connection.execute(
        text(
            "UPDATE worker_ephemeral_tokens SET consumed_at = :now "
            "WHERE token_hash = :token_hash AND purpose = 'local_link' "
            "AND consumed_at IS NULL AND expires_at > :now RETURNING worker_id"
        ),
        {"now": now, "token_hash": hash_token(token)},
    ).scalar_one_or_none()
    if worker_id is None:
        return None

    _clean_expired_tokens(connection, now)
    session_token = secrets.token_urlsafe(32)
    connection.execute(
        text(
            "INSERT INTO worker_ephemeral_tokens (token_hash, worker_id, purpose, expires_at) "
            "VALUES (:token_hash, :worker_id, 'local_session', :expires_at)"
        ),
        {
            "token_hash": hash_token(session_token),
            "worker_id": worker_id,
            "expires_at": now + timedelta(hours=session_hours),
        },
    )
    return worker_id, session_token


def _resolve_token(
    connection: Connection, token: str | None, purpose: str, now: datetime
) -> str | None:
    """Resolve an unexpired ephemeral token for its expected purpose."""
    if not token:
        return None
    return connection.execute(
        text(
            "SELECT worker_id FROM worker_ephemeral_tokens "
            "WHERE token_hash = :token_hash AND purpose = :purpose AND expires_at > :now"
        ),
        {"token_hash": hash_token(token), "purpose": purpose, "now": now},
    ).scalar_one_or_none()


def resolve_local_worker(
    connection: Connection, presence_token: str | None, session_token: str | None, now: datetime
) -> str | None:
    """Resolve a present worker first, then a browser session, if the worker exists."""
    worker_id = _resolve_token(connection, presence_token, "presence", now)
    if worker_id is None:
        worker_id = _resolve_token(connection, session_token, "local_session", now)
    return worker_id if worker_id is not None and get_worker(connection, worker_id) is not None else None


def request_local_worker(request: Request, connection: Connection, now: datetime) -> str | None:
    """Resolve the worker from the presence header or local-worker cookie."""
    return resolve_local_worker(
        connection,
        request.headers.get(presence_header),
        request.cookies.get(local_cookie),
        now,
    )
