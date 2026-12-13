"""Dispatch worker watchfolder scans and manage their lifecycle."""

# IMPORTS
from datetime import datetime, timedelta
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.common.path_ref import path_location
from marathon.common.worker_paths import share_root
from marathon.modules.watchfolder.rules import read_settings
from marathon.server.config import EngineConfig
from marathon.server.db.watch_writes import WatchClaim, claim_due_modules, record_watch_error, sync_watch_modules
from marathon.server.db.worker_scan_requests import (
    abort_scan_request,
    create_scan_request,
    delete_scan_request,
    has_open_scan_request,
    open_scan_requests,
)
from marathon.server.engine.share_reach import (
    load_reach_context,
    request_missing_checks,
    unreached_share,
    worker_reach,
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
        return f"{name} nimmt keine neuen Jobs an"
    if worker["status"] == "stopping":
        return f"{name} wird gestoppt"
    if not worker["client_available"]:
        return f"{name} ist nicht verfügbar"
    if not _supports_watchfolder(worker):
        return f"{name} kann keine Watchfolder prüfen"
    return None


def _network_worker(
    connection: Connection, share: str, now: datetime
) -> tuple[dict[str, Any] | None, str | None]:
    rows = connection.execute(
        text(
            "SELECT id, name, status, online, approved, client_available, skills, capabilities "
            "FROM workers"
        )
    ).mappings().all()
    candidates = [dict(row) for row in rows if _supports_watchfolder(row)]
    if not candidates:
        return None, "Kein Worker für den Watchfolder verfügbar"

    context = load_reach_context(connection, now)
    reachable = []
    pending = False
    candidate_ids = []
    for worker in candidates:
        worker_id = worker["id"]
        candidate_ids.append(worker_id)
        state, _ = worker_reach(context, worker_id, [share])
        if state == "reachable":
            reachable.append(worker)
        elif state == "pending":
            pending = True
            request_missing_checks(connection, context, worker_id, [share], now)

    if not reachable:
        if pending:
            return None, None
        missing_share = unreached_share(context, candidate_ids, [share])
        return None, f"Kein Worker erreicht {missing_share}"

    server_worker = next((worker for worker in reachable if worker["id"] == "server-worker"), None)
    if server_worker is not None:
        return server_worker, None
    return min(
        reachable,
        key=lambda worker: (
            worker["skills"].index("watchfolder"),
            worker["name"],
            worker["id"],
        ),
    ), None


def _request_worker(
    connection: Connection, settings: dict[str, Any], now: datetime
) -> tuple[dict[str, Any] | None, str | None]:
    watch_settings = read_settings(settings)
    if path_location(watch_settings.path) == "network":
        share = share_root(watch_settings.path)
        if share is None:
            return None, "Kein Worker für den Watchfolder verfügbar"
        return _network_worker(connection, share, now)

    worker_id = watch_settings.worker_id
    if worker_id is None:
        return None, "Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen"
    worker = _worker(connection, worker_id)
    return worker, _local_worker_error(worker)


def _unresponsive_reason(request: dict[str, Any]) -> str:
    worker_name = request["worker_name"] or request["worker_id"]
    path = read_settings(request["settings"]).path
    return f"{worker_name} antwortet nicht – Scan von {path} abgebrochen"


def _process_open_request(
    connection: Connection, request: dict[str, Any], now: datetime, config: EngineConfig
) -> int:
    request_id = request["id"]
    state = request["scan_state"]
    if state in {"aborted", "completed"} or request["deleted_at"] is not None:
        delete_scan_request(connection, request_id)
        return 1

    workflow_active = bool(request["active"])
    if state == "pending":
        if not workflow_active:
            delete_scan_request(connection, request_id)
            return 1
        if request["expires_at"] <= now:
            abort_scan_request(connection, request, _unresponsive_reason(request), now)
            return 1
        return 0

    if state != "running":
        return 0
    path = read_settings(request["settings"]).path
    if not workflow_active:
        reason = f"Scan von {path} abgebrochen: Workflow gestoppt"
    elif request["pausing"] or request["paused"]:
        reason = f"Scan von {path} abgebrochen: Workflow pausiert"
    elif request["worker_status"] in {"stopping", "stopped"}:
        reason = f"Scan von {path} abgebrochen: Worker gestoppt"
    else:
        last_activity = request["last_heartbeat_at"] or request["picked_at"]
        if last_activity > now - timedelta(seconds=config.scan_heartbeat_timeout_s):
            return 0
        reason = _unresponsive_reason(request)
    abort_scan_request(connection, request, reason, now)
    return 1


def _process_open_requests(connection: Connection, now: datetime, config: EngineConfig) -> int:
    requests = open_scan_requests(connection)
    processed = 0
    for request in requests:
        try:
            with connection.begin_nested():
                request_count = _process_open_request(connection, request, now, config)
            processed += request_count
        except Exception as error:
            _logger.warning("Watchfolder-Anfrage konnte nicht verarbeitet werden (%s)", type(error).__name__)
            try:
                with connection.begin_nested():
                    delete_scan_request(connection, request["id"])
                processed += 1
            except Exception as delete_error:
                _logger.warning("Watchfolder-Anfrage konnte nicht entfernt werden (%s)", type(delete_error).__name__)
    return processed


def _request_claim(connection: Connection, claim: WatchClaim, now: datetime) -> None:
    if has_open_scan_request(connection, claim.workflow_id, claim.module_id, now):
        connection.execute(
            text(
                "UPDATE worker_scan_requests SET next_scan_at = :next_scan_at "
                "WHERE workflow_id = :workflow_id AND module_id = :module_id "
                "AND scan_state IN ('pending', 'running') "
                "AND (scan_state <> 'pending' OR expires_at > :now)"
            ),
            {
                "workflow_id": claim.workflow_id,
                "module_id": claim.module_id,
                "next_scan_at": claim.next_scan_at,
                "now": now,
            },
        )
        return

    worker, error = _request_worker(connection, claim.settings, now)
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


def run_watch_scans(
    connection: Connection, now: datetime, config: EngineConfig | None = None
) -> int:
    """Process worker scan lifecycles, then request scans for due watch modules."""
    scan_config = config if config is not None else EngineConfig()
    processed = _process_open_requests(connection, now, scan_config)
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
