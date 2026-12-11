"""Persistence helpers for worker filesystem requests."""

# IMPORTS
from datetime import datetime, timedelta
import secrets
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection


# CONFIG
fs_request_timeout_s = 10
fs_request_keep_s = 60
fs_error_kinds = ("not_found", "no_access", "unreadable", "busy")


# FUNC
def create_fs_request(
    connection: Connection,
    worker_id: str,
    path: str,
    include_files: bool,
    now: datetime,
) -> str:
    """Create a short-lived filesystem request and return its identifier."""
    request_id = "fsr_" + secrets.token_urlsafe(12)
    connection.execute(
        text(
            "INSERT INTO worker_fs_requests (id, worker_id, path, include_files, expires_at) "
            "VALUES (:id, :worker_id, :path, :include_files, :expires_at)"
        ),
        {
            "id": request_id,
            "worker_id": worker_id,
            "path": path,
            "include_files": include_files,
            "expires_at": now + timedelta(seconds=fs_request_timeout_s),
        },
    )
    return request_id


def take_fs_requests(connection: Connection, worker_id: str, now: datetime) -> list[dict[str, Any]]:
    """Mark pending, unexpired requests as picked and return them oldest first."""
    rows = connection.execute(
        text(
            "UPDATE worker_fs_requests SET picked_at = :now "
            "WHERE worker_id = :worker_id AND picked_at IS NULL AND expires_at > :now "
            "RETURNING id, path, include_files, created_at, purpose"
        ),
        {"worker_id": worker_id, "now": now},
    ).mappings().all()
    rows.sort(key=lambda row: (row["created_at"], row["id"]))
    return [
        {
            "id": row["id"],
            "path": row["path"],
            "include_files": row["include_files"],
            "purpose": row["purpose"],
        }
        for row in rows
    ]


def store_fs_result(
    connection: Connection,
    request_id: str,
    worker_id: str,
    now: datetime,
    result: dict[str, Any] | None,
    error: str | None,
) -> bool:
    """Store one result from the matching worker while the request is active."""
    statement = text(
        "UPDATE worker_fs_requests SET result = :result, error = :error "
        "WHERE id = :id AND worker_id = :worker_id AND expires_at > :now "
        "AND result IS NULL AND error IS NULL"
    ).bindparams(bindparam("result", type_=JSONB))
    updated = connection.execute(
        statement,
        {
            "id": request_id,
            "worker_id": worker_id,
            "now": now,
            "result": result,
            "error": error,
        },
    )
    return updated.rowcount == 1


def read_fs_request(connection: Connection, request_id: str) -> dict[str, Any] | None:
    """Read a filesystem request's owner, outcome, and expiry."""
    row = connection.execute(
        text(
            "SELECT worker_id, result, error, expires_at "
            "FROM worker_fs_requests WHERE id = :id"
        ),
        {"id": request_id},
    ).mappings().one_or_none()
    return dict(row) if row is not None else None


def delete_fs_request(connection: Connection, request_id: str) -> None:
    """Delete one filesystem request."""
    connection.execute(
        text("DELETE FROM worker_fs_requests WHERE id = :id"), {"id": request_id}
    )


def purge_fs_requests(connection: Connection, now: datetime) -> int:
    """Delete filesystem requests older than the retention period."""
    deleted = connection.execute(
        text("DELETE FROM worker_fs_requests WHERE created_at < :cutoff"),
        {"cutoff": now - timedelta(seconds=fs_request_keep_s)},
    )
    return int(deleted.rowcount or 0)
