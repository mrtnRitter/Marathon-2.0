"""Database writes and queries for administrator-managed users."""

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError

from marathon.server.auth.codes import emergency_user_id, get_allowed_domains, test_dummy_user_id, unlock
from marathon.server.auth.devices import device_label
from marathon.server.auth.names import user_sort_key


class UserShareConflict(Exception):
    """Raised when concurrent changes prevent deleting a user."""


class UserNotFound(Exception):
    """Raised when a requested account does not exist."""


class UserProtected(Exception):
    """Raised when the fixed emergency account cannot be deleted."""


class ServerAccountFieldsConflict(Exception):
    """Raised when fields other than the server email are changed."""


class EmailTaken(Exception):
    """Raised when another account already owns the requested email address."""


class EmailDomainNotAllowed(Exception):
    """Raised when an email domain is not configured for sign-in."""


class TestDummyProtected(Exception):
    """Raised when the test-dummy account's name or email would change."""


class SessionNotFound(Exception):
    """Raised when a session does not belong to the requested user."""


_server_email_setting_key = "auth.server_email"


_USER_SELECT = """
SELECT u.id, u.email, u.display_name, u.role, u.created_at, u.last_login_at,
       count(s.id) FILTER (WHERE s.expires_at > now()) AS session_count,
       CASE WHEN l.locked_until > now() THEN l.locked_until ELSE NULL END AS locked_until
FROM users AS u
LEFT JOIN sessions AS s ON s.user_id = u.id
LEFT JOIN auth_locks AS l ON l.email = u.email
"""


def _timestamp(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _user_payload(row: Mapping[str, object]) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "role": row["role"],
        "protected": row["id"] == emergency_user_id,
        "created_at": _timestamp(row["created_at"]),
        "last_login_at": _timestamp(row["last_login_at"]),
        "session_count": row["session_count"],
        "locked_until": _timestamp(row["locked_until"]),
    }


def server_email(connection: Connection) -> str:
    """Return the configured email address for the protected server account."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _server_email_setting_key}
    ).scalar_one_or_none()
    return value if isinstance(value, str) else ""


def set_server_email(connection: Connection, email: str) -> None:
    """Save the protected server account email as a JSON string setting."""
    statement = text(
        "INSERT INTO settings (key, value) VALUES (:key, :value) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
    ).bindparams(bindparam("value", type_=JSONB))
    connection.execute(statement, {"key": _server_email_setting_key, "value": email})


def bug_report_recipients(connection: Connection) -> list[str]:
    """Return distinct, sorted bug-report recipients from admins and the server setting."""
    admin_emails = connection.execute(
        text("SELECT email FROM users WHERE role = 'admin' AND id NOT IN (:emergency_id, :test_dummy_id)"),
        {"emergency_id": emergency_user_id, "test_dummy_id": test_dummy_user_id},
    ).scalars()
    recipients = {email for email in admin_emails if isinstance(email, str) and email}
    configured_server_email = server_email(connection)
    if configured_server_email:
        recipients.add(configured_server_email)
    return sorted(recipients)


def user_exists(connection: Connection, user_id: str) -> bool:
    """Return whether an account exists."""
    return bool(connection.execute(text("SELECT EXISTS (SELECT 1 FROM users WHERE id = :id)"), {"id": user_id}).scalar_one())


def get_user(connection: Connection, user_id: str) -> dict | None:
    """Return a user record with its current session and lock summary."""
    row = connection.execute(
        text(_USER_SELECT + "WHERE u.id = :id GROUP BY u.id, l.locked_until"), {"id": user_id}
    ).mappings().one_or_none()
    if row is None:
        return None
    user = _user_payload(row)
    if row["id"] == emergency_user_id:
        user["email"] = server_email(connection)
    return user


def list_users(connection: Connection) -> list[dict]:
    """List users by display name with active-session and lock summaries."""
    rows = connection.execute(
        text(_USER_SELECT + "GROUP BY u.id, l.locked_until")
    ).mappings()
    users = [_user_payload(row) for row in rows]
    configured_server_email = server_email(connection)
    for user in users:
        if user["id"] == emergency_user_id:
            user["email"] = configured_server_email
    return sorted(
        users, key=lambda user: (*user_sort_key(user["display_name"], user["email"]), user["id"])
    )


def set_initial_name(connection: Connection, user_id: str, name: str) -> dict | None:
    """Set a user's name only while its stored name is empty."""
    row = connection.execute(
        text(
            "UPDATE users SET display_name = :name WHERE id = :id AND display_name = '' "
            "RETURNING id, email, display_name, role"
        ),
        {"name": name, "id": user_id},
    ).mappings().one_or_none()
    return dict(row) if row is not None else None


def update_user(
    connection: Connection,
    user_id: str,
    *,
    role: str | None = None,
    name: str | None = None,
    email: str | None = None,
) -> dict:
    """Atomically update user details while enforcing account protection rules."""
    connection.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
    row = connection.execute(
        text("SELECT id, email, display_name, role FROM users WHERE id = :id FOR UPDATE"), {"id": user_id}
    ).mappings().one_or_none()
    if row is None:
        raise UserNotFound
    if row["id"] == emergency_user_id:
        raise ServerAccountFieldsConflict
    if row["id"] == test_dummy_user_id and (name is not None or email is not None):
        raise TestDummyProtected
    old_email = row["email"]
    new_email = email if email is not None else old_email
    if email is not None and email != old_email:
        domain = email.rsplit("@", 1)[1]
        if domain not in get_allowed_domains(connection):
            raise EmailDomainNotAllowed
        email_exists = connection.execute(
            text("SELECT EXISTS (SELECT 1 FROM users WHERE email = :email AND id <> :id)"),
            {"email": email, "id": user_id},
        ).scalar_one()
        if email_exists:
            raise EmailTaken

    connection.execute(
        text("UPDATE users SET role = :role, display_name = :name, email = :email WHERE id = :id"),
        {
            "role": role if role is not None else row["role"],
            "name": name if name is not None else row["display_name"],
            "email": new_email,
            "id": user_id,
        },
    )
    if new_email != old_email:
        connection.execute(
            text("UPDATE auth_codes SET consumed_at = now() WHERE email = :email AND consumed_at IS NULL"),
            {"email": old_email},
        )
    return get_user(connection, user_id)


def delete_user(connection: Connection, user_id: str) -> None:
    """Delete an account and clean up its transitive delegations in the same transaction."""
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    try:
        _delete_user(connection, user_id)
    except OperationalError as error:
        if getattr(error.orig, "sqlstate", None) not in {"55P03", "40P01"}:
            raise
        raise UserShareConflict from error


def _delete_user(connection: Connection, user_id: str) -> None:
    connection.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
    row = connection.execute(
        text("SELECT id, email, role FROM users WHERE id = :id FOR UPDATE"), {"id": user_id}
    ).mappings().one_or_none()
    if row is None:
        raise UserNotFound
    if row["id"] == emergency_user_id:
        raise UserProtected
    connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})


def unlock_user(connection: Connection, user_id: str) -> bool:
    """Clear login lock and failure history for an existing user."""
    email = connection.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user_id}).scalar_one_or_none()
    if email is None:
        return False
    unlock(connection, email)
    return True


def list_user_sessions(connection: Connection, user_id: str, current_session_id: str) -> list[dict]:
    """List active sessions newest first, marking the caller's session."""
    if not user_exists(connection, user_id):
        raise UserNotFound
    rows = connection.execute(
        text(
            "SELECT id, user_agent, device_label, created_at, last_seen_at, expires_at FROM sessions "
            "WHERE user_id = :user_id AND expires_at > now() ORDER BY created_at DESC"
        ),
        {"user_id": user_id},
    ).mappings()
    return [
        {
            "id": row["id"],
            "user_agent": row["user_agent"],
            "device": row["device_label"] or device_label(row["user_agent"], None),
            "created_at": _timestamp(row["created_at"]),
            "last_seen_at": _timestamp(row["last_seen_at"]),
            "expires_at": _timestamp(row["expires_at"]),
            "current": row["id"] == current_session_id,
        }
        for row in rows
    ]


def revoke_user_session(connection: Connection, user_id: str, session_id: str) -> None:
    """Revoke one session belonging to the requested user."""
    if not user_exists(connection, user_id):
        raise UserNotFound
    result = connection.execute(
        text("DELETE FROM sessions WHERE id = :session_id AND user_id = :user_id"),
        {"session_id": session_id, "user_id": user_id},
    )
    if result.rowcount == 0:
        raise SessionNotFound


def revoke_user_sessions(connection: Connection, user_id: str) -> None:
    """Revoke all sessions belonging to an existing user."""
    if not user_exists(connection, user_id):
        raise UserNotFound
    connection.execute(text("DELETE FROM sessions WHERE user_id = :user_id"), {"user_id": user_id})


def list_user_directory(connection: Connection) -> list[dict]:
    """List the minimal user directory in display-name order."""
    rows = connection.execute(
        text("SELECT id, email, display_name FROM users WHERE id <> :emergency_id"),
        {"emergency_id": emergency_user_id},
    ).mappings()
    users = [dict(row) for row in rows]
    return sorted(
        users, key=lambda user: (*user_sort_key(user["display_name"], user["email"]), user["id"])
    )
