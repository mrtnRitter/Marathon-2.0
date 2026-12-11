"""Persistence helpers for worker share reachability checks."""

# IMPORTS
from datetime import datetime, timedelta
import secrets

from sqlalchemy import text
from sqlalchemy.engine import Connection


# CONFIG
share_check_ttl_s = 300
share_check_timeout_s = 10


# FUNC
def reachability(connection: Connection, now: datetime) -> dict[tuple[str, str], bool]:
    """Return unexpired reachability results keyed by worker and share."""
    rows = connection.execute(
        text(
            "SELECT worker_id, share_key, reachable FROM worker_share_reachability "
            "WHERE expires_at > :now"
        ),
        {"now": now},
    ).mappings().all()
    return {(row["worker_id"], row["share_key"]): row["reachable"] for row in rows}


def open_share_checks(connection: Connection) -> set[tuple[str, str]]:
    """Return worker/share pairs that currently have a share check request."""
    rows = connection.execute(
        text("SELECT worker_id, share_key FROM worker_fs_requests WHERE purpose = 'share_check'")
    ).all()
    return {(row.worker_id, row.share_key) for row in rows}


def request_share_check(
    connection: Connection, worker_id: str, share_key: str, worker_path: str, now: datetime
) -> bool:
    """Create one short-lived share check unless that worker/share is already pending."""
    result = connection.execute(
        text(
            "INSERT INTO worker_fs_requests "
            "(id, worker_id, path, include_files, expires_at, purpose, share_key) "
            "VALUES (:id, :worker_id, :path, false, :expires_at, 'share_check', :share_key) "
            "ON CONFLICT (worker_id, share_key) WHERE purpose = 'share_check' DO NOTHING "
            "RETURNING id"
        ),
        {
            "id": "fsr_" + secrets.token_urlsafe(12),
            "worker_id": worker_id,
            "path": worker_path,
            "expires_at": now + timedelta(seconds=share_check_timeout_s),
            "share_key": share_key,
        },
    )
    return result.scalar_one_or_none() is not None


def _upsert_reachability(
    connection: Connection, worker_id: str, share_key: str, reachable: bool, now: datetime
) -> None:
    connection.execute(
        text(
            "INSERT INTO worker_share_reachability "
            "(worker_id, share_key, reachable, checked_at, expires_at) "
            "VALUES (:worker_id, :share_key, :reachable, :now, :expires_at) "
            "ON CONFLICT (worker_id, share_key) DO UPDATE SET "
            "reachable = EXCLUDED.reachable, checked_at = EXCLUDED.checked_at, "
            "expires_at = EXCLUDED.expires_at"
        ),
        {
            "worker_id": worker_id,
            "share_key": share_key,
            "reachable": reachable,
            "now": now,
            "expires_at": now + timedelta(seconds=share_check_ttl_s),
        },
    )


def complete_share_check(connection: Connection, request_id: str, now: datetime) -> None:
    """Store a completed share check and delete its request."""
    row = connection.execute(
        text(
            "SELECT worker_id, share_key, purpose, error "
            "FROM worker_fs_requests WHERE id = :request_id"
        ),
        {"request_id": request_id},
    ).mappings().one_or_none()
    if row is None or row["purpose"] != "share_check":
        return
    if row["error"] != "busy":
        _upsert_reachability(
            connection, row["worker_id"], row["share_key"], row["error"] is None, now
        )
    connection.execute(
        text("DELETE FROM worker_fs_requests WHERE id = :request_id"),
        {"request_id": request_id},
    )


def expire_share_checks(connection: Connection, now: datetime) -> int:
    """Mark unanswered expired checks unreachable and remove their requests."""
    rows = connection.execute(
        text(
            "DELETE FROM worker_fs_requests "
            "WHERE purpose = 'share_check' AND expires_at <= :now "
            "AND result IS NULL AND error IS NULL "
            "RETURNING worker_id, share_key"
        ),
        {"now": now},
    ).mappings().all()
    for row in rows:
        _upsert_reachability(connection, row["worker_id"], row["share_key"], False, now)
    return len(rows)
