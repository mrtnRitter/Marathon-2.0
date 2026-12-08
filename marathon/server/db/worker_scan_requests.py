"""Persistence helpers for worker watchfolder scan requests."""

# IMPORTS
from datetime import datetime, timedelta
import secrets
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.modules.watchfolder.rules import read_settings


# CONFIG
scan_request_timeout_s = 60
scan_result_max_files = 100_000


# FUNC
def create_scan_request(
    connection: Connection,
    worker_id: str,
    workflow_id: str,
    module_id: str,
    module_name: str,
    next_scan_at: datetime,
    settings: dict[str, Any],
    now: datetime,
) -> str:
    """Create a short-lived scan request and return its identifier."""
    request_id = "scr_" + secrets.token_urlsafe(12)
    statement = text(
        "INSERT INTO worker_scan_requests "
        "(id, worker_id, workflow_id, module_id, module_name, next_scan_at, settings, expires_at) "
        "VALUES (:id, :worker_id, :workflow_id, :module_id, :module_name, :next_scan_at, :settings, :expires_at)"
    ).bindparams(bindparam("settings", type_=JSONB))
    connection.execute(
        statement,
        {
            "id": request_id,
            "worker_id": worker_id,
            "workflow_id": workflow_id,
            "module_id": module_id,
            "module_name": module_name,
            "next_scan_at": next_scan_at,
            "settings": settings,
            "expires_at": now + timedelta(seconds=scan_request_timeout_s),
        },
    )
    return request_id


def has_open_scan_request(connection: Connection, workflow_id: str, module_id: str, now: datetime) -> bool:
    """Return whether the workflow module has an unanswered active request."""
    return bool(connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM worker_scan_requests "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id "
            "AND result IS NULL AND error IS NULL AND expires_at > :now)"
        ),
        {"workflow_id": workflow_id, "module_id": module_id, "now": now},
    ).scalar_one())


def take_scan_requests(connection: Connection, worker_id: str, now: datetime) -> list[dict[str, Any]]:
    """Pick pending, unexpired requests and return normalized scan settings."""
    rows = connection.execute(
        text(
            "UPDATE worker_scan_requests SET picked_at = :now "
            "WHERE worker_id = :worker_id AND picked_at IS NULL AND expires_at > :now "
            "RETURNING id, settings, created_at"
        ),
        {"worker_id": worker_id, "now": now},
    ).mappings().all()
    requests = []
    for row in sorted(rows, key=lambda item: (item["created_at"], item["id"])):
        try:
            settings = read_settings(row["settings"])
        except ValueError:
            continue
        requests.append({
            "id": row["id"],
            "path": settings.path,
            "recursive": settings.recursive,
            "include": list(settings.include),
            "exclude": list(settings.exclude),
        })
    return requests


def store_scan_result(
    connection: Connection,
    request_id: str,
    worker_id: str,
    now: datetime,
    files: list[dict[str, Any]] | None,
    error: str | None,
) -> bool:
    """Store one result from the owning worker while the request is active."""
    statement = text(
        "UPDATE worker_scan_requests SET result = :result, error = :error "
        "WHERE id = :id AND worker_id = :worker_id AND expires_at > :now "
        "AND result IS NULL AND error IS NULL"
    ).bindparams(bindparam("result", type_=JSONB))
    updated = connection.execute(
        statement,
        {
            "id": request_id,
            "worker_id": worker_id,
            "now": now,
            "result": {"files": files} if error is None else None,
            "error": error,
        },
    )
    return updated.rowcount == 1


def finished_scan_requests(connection: Connection, now: datetime) -> list[dict[str, Any]]:
    """Lock completed or expired scan requests in stable creation order."""
    rows = connection.execute(
        text(
            "SELECT * FROM worker_scan_requests "
            "WHERE result IS NOT NULL OR error IS NOT NULL OR expires_at <= :now "
            "ORDER BY created_at, id FOR UPDATE SKIP LOCKED"
        ),
        {"now": now},
    ).mappings().all()
    return [dict(row) for row in rows]


def delete_scan_request(connection: Connection, request_id: str) -> None:
    """Delete one scan request."""
    connection.execute(
        text("DELETE FROM worker_scan_requests WHERE id = :id"), {"id": request_id}
    )
