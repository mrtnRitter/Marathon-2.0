"""Test-only authentication helpers for API requests."""

from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.server.api.deps import current_user
from marathon.server.auth.sessions import AuthUser


def sign_in(app: FastAPI, user: AuthUser | None = None) -> AuthUser:
    """Override browser authentication with the supplied or default admin."""
    signed_in_user = user or AuthUser("test-admin", "admin@test.local", "Test Admin", "admin", "test-session")
    app.dependency_overrides[current_user] = lambda: signed_in_user
    return signed_in_user


def create_test_user(connection: Connection, email: str, role: str = "user") -> AuthUser:
    """Insert and return a database user for API tests."""
    normalized_email = email.strip().casefold()
    user_id = f"test-{uuid4().hex}"
    connection.execute(
        text("INSERT INTO users (id, email, display_name, role) VALUES (:id, :email, '', :role)"),
        {"id": user_id, "email": normalized_email, "role": role},
    )
    return AuthUser(user_id, normalized_email, "", role, "test-session")


def create_users(
    connection: Connection,
    *roles: str,
    email_domain: str = "test.local",
) -> dict[str, AuthUser]:
    """Create named test users, assigning the admin role only to ``admin``."""
    return {
        role: create_test_user(
            connection,
            f"{role}@{email_domain}",
            "admin" if role == "admin" else "user",
        )
        for role in roles
    }


def share_workflow(
    connection: Connection,
    workflow_id: str,
    user_id: str | None,
    access: str,
) -> None:
    """Insert a direct or all-users workflow share for database tests."""
    connection.execute(
        text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', :workflow_id, :user_id, :access)"
        ),
        {"workflow_id": workflow_id, "user_id": user_id, "access": access},
    )


def edit_lock_headers(client: Any, object_type: str, object_id: str) -> dict[str, str]:
    """Acquire an edit lock and return its request header."""
    response = client.post(f"/api/v1/access/{object_type}/{object_id}/lock")
    assert response.status_code == 200, response.text
    return {"X-Edit-Lock": response.json()["token"]}
