"""Persistence helpers for worker watchfolder scan requests."""

# IMPORTS
from datetime import datetime, timedelta
import secrets
from typing import Any, Literal

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.modules.watchfolder.rules import read_settings
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.watch_writes import WatchClaim, apply_scan_page, close_aborted_scan, finish_scan, record_watch_error

# CONFIG
scan_request_timeout_s = 60

# FUNC
def create_scan_request(connection: Connection, worker_id: str, workflow_id: str, module_id: str, module_name: str, next_scan_at: datetime, settings: dict[str, Any], now: datetime) -> str:
    """Create a short-lived scan request and return its identifier."""
    request_id = "scr_" + secrets.token_urlsafe(12)
    statement = text("INSERT INTO worker_scan_requests "
        "(id, worker_id, workflow_id, module_id, module_name, next_scan_at, settings, expires_at) "
        "VALUES (:id, :worker_id, :workflow_id, :module_id, :module_name, :next_scan_at, :settings, :expires_at)").bindparams(bindparam("settings", type_=JSONB))
    connection.execute(statement, {"id": request_id, "worker_id": worker_id, "workflow_id": workflow_id,
        "module_id": module_id, "module_name": module_name, "next_scan_at": next_scan_at, "settings": settings,
        "expires_at": now + timedelta(seconds=scan_request_timeout_s)})
    return request_id


def has_open_scan_request(connection: Connection, workflow_id: str, module_id: str, now: datetime) -> bool:
    """Return whether a workflow module has a pending, running, or aborted request."""
    return bool(connection.execute(text("SELECT EXISTS (SELECT 1 FROM worker_scan_requests "
        "WHERE workflow_id = :workflow_id AND module_id = :module_id "
        "AND scan_state IN ('pending', 'running', 'aborted') "
        "AND (scan_state <> 'pending' OR expires_at > :now))"),
        {"workflow_id": workflow_id, "module_id": module_id, "now": now}).scalar_one())


def take_scan_requests(connection: Connection, worker_id: str, now: datetime) -> list[dict[str, Any]]:
    """Pick pending, unexpired requests and return normalized scan settings."""
    rows = connection.execute(text("UPDATE worker_scan_requests SET picked_at = :now, scan_state = 'running' "
        "WHERE worker_id = :worker_id AND scan_state = 'pending' AND picked_at IS NULL AND expires_at > :now "
        "RETURNING id, settings, created_at"), {"worker_id": worker_id, "now": now}).mappings().all()
    requests = []
    for row in sorted(rows, key=lambda item: (item["created_at"], item["id"])):
        try:
            settings = read_settings(row["settings"])
        except ValueError:
            continue
        requests.append({"id": row["id"], "path": settings.path, "recursive": settings.recursive,
            "include": list(settings.include), "exclude": list(settings.exclude)})
    return requests


def _workflow_is_active(connection: Connection, workflow_id: str) -> bool:
    return bool(connection.execute(text("SELECT EXISTS (SELECT 1 FROM workflows WHERE id = :workflow_id AND deleted_at IS NULL AND active)"), {"workflow_id": workflow_id}).scalar_one())


def _locked_scan_request(connection: Connection, request_id: str, worker_id: str) -> dict[str, Any] | None:
    row = connection.execute(text("SELECT * FROM worker_scan_requests WHERE id = :id FOR UPDATE"), {"id": request_id}).mappings().one_or_none()
    if row is None or row["worker_id"] != worker_id:
        return None
    return dict(row)


def abort_scan_request(connection: Connection, request: dict[str, Any], reason: str, now: datetime) -> None:
    """Mark a scan aborted, preserve accepted pages, and record its module error."""
    connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'aborted', error = :reason WHERE id = :id"), {"id": request["id"], "reason": reason})
    close_aborted_scan(connection, request["workflow_id"], request["module_id"])
    record_watch_error(connection, request["workflow_id"], request["module_id"], reason)


def accept_scan_page(connection: Connection, request_id: str, worker_id: str, seq: int, files: list[dict[str, Any]], done: bool, now: datetime) -> Literal["ok", "unknown", "inactive", "gap"]:
    """Apply one page under the request-row lock and acknowledge its sequence."""
    request = _locked_scan_request(connection, request_id, worker_id)
    if request is None:
        return "unknown"
    if request["scan_state"] in {"completed", "aborted"} or (request["scan_state"] == "pending" and request["expires_at"] <= now):
        return "inactive"
    if request["scan_state"] == "pending":
        connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'running', picked_at = COALESCE(picked_at, :now) WHERE id = :id"), {"id": request_id, "now": now})
    if seq < request["next_seq"]:
        connection.execute(text("UPDATE worker_scan_requests SET last_heartbeat_at = :now WHERE id = :id"), {"id": request_id, "now": now})
        return "ok"
    if seq > request["next_seq"]:
        abort_scan_request(connection, request, "Seitenfolge unvollständig", now)
        return "gap"
    if not _workflow_is_active(connection, request["workflow_id"]):
        connection.execute(text("DELETE FROM worker_scan_requests WHERE id = :id"), {"id": request_id})
        return "inactive"
    claim = WatchClaim(request["workflow_id"], request["module_id"], request["module_name"], request["settings"], request["next_scan_at"])
    listing = {item["path"]: FileStat(item["size"], item["mtime_ns"]) for item in files}
    apply_scan_page(connection, claim, request["scan_no"], listing, now)
    connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'running', next_seq = next_seq + 1, last_heartbeat_at = :now WHERE id = :id"), {"id": request_id, "now": now})
    if done:
        recovery_message = finish_scan(connection, claim, request["scan_no"], now)
        if recovery_message is not None:
            connection.execute(text("INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) VALUES (:workflow_id, :module_id, NULL, 'info', :text)"), {"workflow_id": request["workflow_id"], "module_id": request["module_id"], "text": recovery_message})
        connection.execute(text("DELETE FROM worker_scan_requests WHERE id = :id"), {"id": request_id})
    return "ok"


def record_scan_heartbeat(connection: Connection, request_id: str, worker_id: str, now: datetime) -> Literal["ok", "unknown", "inactive"]:
    """Refresh an active scan's heartbeat while locking its request row."""
    request = _locked_scan_request(connection, request_id, worker_id)
    if request is None:
        return "unknown"
    if request["scan_state"] in {"completed", "aborted"} or (request["scan_state"] == "pending" and request["expires_at"] <= now):
        return "inactive"
    if not _workflow_is_active(connection, request["workflow_id"]):
        connection.execute(text("DELETE FROM worker_scan_requests WHERE id = :id"), {"id": request_id})
        return "inactive"
    connection.execute(text("UPDATE worker_scan_requests SET scan_state = 'running', picked_at = COALESCE(picked_at, :now), last_heartbeat_at = :now WHERE id = :id"), {"id": request_id, "now": now})
    return "ok"


def record_scan_error(connection: Connection, request_id: str, worker_id: str, error: str, now: datetime) -> Literal["ok", "unknown", "inactive"]:
    """Abort an active scan after receiving a worker-side listing error."""
    request = _locked_scan_request(connection, request_id, worker_id)
    if request is None:
        return "unknown"
    if request["scan_state"] in {"completed", "aborted"}:
        return "inactive"
    abort_scan_request(connection, request, error, now)
    return "ok"


def open_scan_requests(connection: Connection) -> list[dict[str, Any]]:
    """Lock and return scan requests with current worker and workflow state."""
    rows = connection.execute(text(
        "SELECT request.*, worker.name AS worker_name, worker.status AS worker_status, "
        "workflow.active, workflow.paused, workflow.pausing, workflow.deleted_at "
        "FROM worker_scan_requests AS request "
        "LEFT JOIN workers AS worker ON worker.id = request.worker_id "
        "LEFT JOIN workflows AS workflow ON workflow.id = request.workflow_id "
        "ORDER BY request.created_at, request.id "
        "FOR UPDATE OF request SKIP LOCKED"
    )).mappings().all()
    return [dict(row) for row in rows]


def delete_scan_request(connection: Connection, request_id: str) -> None:
    """Delete one scan request."""
    connection.execute(text("DELETE FROM worker_scan_requests WHERE id = :id"), {"id": request_id})
