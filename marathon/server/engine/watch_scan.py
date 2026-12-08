"""Dispatch worker watchfolder scans and apply completed scan results."""

# IMPORTS
from datetime import datetime
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.common.path_ref import path_location
from marathon.modules.watchfolder.rules import read_settings
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.watch_writes import (
    WatchClaim,
    apply_scan,
    claim_due_modules,
    record_watch_error,
    sync_watch_modules,
)
from marathon.server.db.worker_scan_requests import (
    create_scan_request,
    delete_scan_request,
    finished_scan_requests,
)


# CONFIG
_logger = logging.getLogger("marathon.engine.watch_scan")


# FUNC
def _supports_watchfolder(worker: dict[str, Any]) -> bool:
    return (
        worker["status"] == "ready"
        and worker["online"]
        and worker["approved"]
        and worker["client_available"]
        and "watchfolder" in (worker["skills"] or [])
        and "watchfolder" in (worker["capabilities"] or [])
    )


def _worker(connection: Connection, worker_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        text(
            "SELECT id, name, status, online, approved, client_available, skills, capabilities "
            "FROM workers WHERE id = :worker_id"
        ),
        {"worker_id": worker_id},
    ).mappings().one_or_none()
    return dict(row) if row is not None else None


def _local_worker_error(worker: dict[str, Any] | None) -> str | None:
    if worker is None:
        return "Worker oder Pfad existiert nicht mehr"
    name = worker["name"]
    if not worker["online"]:
        return f"{name} ist offline"
    if not worker["approved"]:
        return f"{name} wartet auf Freigabe durch einen Administrator"
    if worker["status"] == "stopped":
        return f"{name} ist gestoppt"
    if worker["status"] == "draining":
        return f"{name} wird pausiert"
    if worker["status"] == "stopping":
        return f"{name} wird gestoppt"
    if not worker["client_available"]:
        return f"{name} ist nicht verfügbar"
    if not _supports_watchfolder(worker):
        return f"{name} kann keine Watchfolder prüfen"
    return None


def _network_worker(connection: Connection) -> dict[str, Any] | None:
    rows = connection.execute(
        text(
            "SELECT id, name, status, online, approved, client_available, skills, capabilities "
            "FROM workers"
        )
    ).mappings().all()
    candidates = [dict(row) for row in rows if _supports_watchfolder(row)]
    server_worker = next((worker for worker in candidates if worker["id"] == "server-worker"), None)
    if server_worker is not None:
        return server_worker
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda worker: (
            worker["skills"].index("watchfolder"),
            worker["name"],
            worker["id"],
        ),
    )


def _request_worker(connection: Connection, settings: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    watch_settings = read_settings(settings)
    if path_location(watch_settings.path) == "network":
        worker = _network_worker(connection)
        return worker, None if worker is not None else "Kein Worker für den Watchfolder verfügbar"

    worker_id = watch_settings.worker_id
    if worker_id is None:
        return None, "Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen"
    worker = _worker(connection, worker_id)
    return worker, _local_worker_error(worker)


def _workflow_is_active(connection: Connection, workflow_id: str) -> bool:
    return bool(connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM workflows WHERE id = :workflow_id "
            "AND deleted_at IS NULL AND active)"
        ),
        {"workflow_id": workflow_id},
    ).scalar_one())


def _apply_finished_request(connection: Connection, request: dict[str, Any], now: datetime) -> None:
    if not _workflow_is_active(connection, request["workflow_id"]):
        delete_scan_request(connection, request["id"])
        return

    if request["result"] is not None:
        listing = {
            item["path"]: FileStat(item["size"], item["mtime_ns"])
            for item in request["result"]["files"]
        }
        claim = WatchClaim(
            request["workflow_id"],
            request["module_id"],
            request["module_name"],
            request["settings"],
            request["next_scan_at"],
        )
        apply_scan(connection, claim, listing, now)
    elif request["error"] is not None:
        record_watch_error(
            connection, request["workflow_id"], request["module_id"], request["error"]
        )
    else:
        worker = _worker(connection, request["worker_id"])
        worker_name = worker["name"] if worker is not None else request["worker_id"]
        path = read_settings(request["settings"]).path
        record_watch_error(
            connection,
            request["workflow_id"],
            request["module_id"],
            f"{worker_name} antwortet nicht – Scan von {path} abgebrochen",
        )
    delete_scan_request(connection, request["id"])


def _process_finished_requests(connection: Connection, now: datetime) -> int:
    requests = finished_scan_requests(connection, now)
    for request in requests:
        try:
            with connection.begin_nested():
                _apply_finished_request(connection, request, now)
        except Exception as error:
            _logger.warning("Watchfolder-Ergebnis konnte nicht verarbeitet werden (%s)", type(error).__name__)
            try:
                with connection.begin_nested():
                    delete_scan_request(connection, request["id"])
            except Exception as delete_error:
                _logger.warning("Watchfolder-Anfrage konnte nicht entfernt werden (%s)", type(delete_error).__name__)
    return len(requests)


def _has_pending_scan_request(
    connection: Connection, workflow_id: str, module_id: str, now: datetime
) -> bool:
    """Return whether an unexpired request still awaits collection."""
    return bool(connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM worker_scan_requests "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id "
            "AND expires_at > :now)"
        ),
        {"workflow_id": workflow_id, "module_id": module_id, "now": now},
    ).scalar_one())


def _request_claim(connection: Connection, claim: WatchClaim, now: datetime) -> None:
    if _has_pending_scan_request(connection, claim.workflow_id, claim.module_id, now):
        connection.execute(
            text(
                "UPDATE worker_scan_requests SET next_scan_at = :next_scan_at "
                "WHERE workflow_id = :workflow_id AND module_id = :module_id "
                "AND expires_at > :now"
            ),
            {
                "workflow_id": claim.workflow_id,
                "module_id": claim.module_id,
                "next_scan_at": claim.next_scan_at,
                "now": now,
            },
        )
        return

    worker, error = _request_worker(connection, claim.settings)
    if error is not None:
        record_watch_error(connection, claim.workflow_id, claim.module_id, error)
        return
    if worker is None:
        return
    create_scan_request(
        connection,
        worker["id"],
        claim.workflow_id,
        claim.module_id,
        claim.module_name,
        claim.next_scan_at,
        claim.settings,
        now,
    )


def run_watch_scans(connection: Connection, now: datetime) -> int:
    """Apply finished worker scans, then request scans for due watch modules."""
    processed = _process_finished_requests(connection, now)
    sync_watch_modules(connection, now)
    claims = claim_due_modules(connection, now)
    for claim in claims:
        try:
            with connection.begin_nested():
                _request_claim(connection, claim, now)
        except Exception as error:
            _logger.warning("Watchfolder-Anfrage konnte nicht angelegt werden (%s)", type(error).__name__)
            try:
                with connection.begin_nested():
                    record_watch_error(
                        connection,
                        claim.workflow_id,
                        claim.module_id,
                        "Watchfolder-Scan konnte nicht angefordert werden",
                    )
            except Exception as record_error:
                _logger.warning("Watchfolder-Fehler konnte nicht gespeichert werden (%s)", type(record_error).__name__)
    return processed + len(claims)
