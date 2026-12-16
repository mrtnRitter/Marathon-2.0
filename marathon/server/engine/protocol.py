"""Database operations for the worker HTTP protocol."""

# IMPORTS
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.common.availability import AvailabilityError, default_availability, normalize_availability
from marathon.common.worker_paths import from_worker_path, to_worker_path
from marathon.modules import module_path_refs
from marathon.server.config import EngineConfig
from marathon.server.engine.flow import asset_file_path
from marathon.server.engine.path_translation import job_for_worker, worker_path_context
from marathon.server.db.settings_writes import credentials_for_paths
from marathon.server.db.worker_fs_requests import take_fs_requests
from marathon.server.db.worker_scan_requests import take_scan_requests
from marathon.server.engine.jobs import (
    JobNotFound,
    JobWorkerMismatch,
    active_job_statuses,
    drop_unstarted_job,
    interrupt_job,
)


# CONFIG
protocol_version = 3
_terminal_job_statuses = ("succeeded", "failed", "cancelled", "interrupted")


# FUNC
def _normalized_availability(value: object) -> dict[str, Any]:
    try:
        return normalize_availability(value)
    except AvailabilityError:
        return default_availability()


def _sends_credentials(worker_id: str, platform: str) -> bool:
    return platform == "Windows" or (worker_id == "server-worker" and platform == "Linux")


def _job_paths(job: Mapping[str, Any]) -> list[str]:
    """Return all outgoing file paths in one job entry."""
    paths: list[str] = []
    settings = job.get("settings")
    if isinstance(settings, Mapping):
        paths.extend(ref.path for _, ref in module_path_refs(str(job.get("type_id", "")), settings))
    assets = job.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, Mapping):
                continue
            asset_path = asset.get("path")
            if isinstance(asset_path, str):
                paths.append(asset_path)
            metadata = asset.get("metadata")
            if isinstance(metadata, Mapping):
                paths.extend(
                    metadata[key] for key in ("path", "source_path")
                    if isinstance(metadata.get(key), str)
                )
    return paths


def register_worker(
    connection: Connection,
    payload: Mapping[str, Any],
    ip_address: str | None,
    now: datetime,
    config: EngineConfig,
) -> dict[str, Any]:
    """Register a server worker or refresh an enrolled worker and its active jobs."""
    worker_id = payload["worker_id"]
    available = payload.get("available", True)
    platform = payload.get("platform", "")
    availability_reason = payload.get("availability_reason", "")[:200]
    worker = connection.execute(
        text("SELECT status, platform FROM workers WHERE id = :worker_id"), {"worker_id": worker_id}
    ).mappings().one_or_none()

    if worker is None:
        if worker_id != "server-worker":
            raise LookupError("Worker unbekannt")
        status = "ready"
        statement = text(
            "INSERT INTO workers (id, name, status, capabilities, skills, online, client_version, platform, "
            "ip_address, last_seen, created_at, client_available, availability_reason) "
            "VALUES (:worker_id, :name, :status, :capabilities, :skills, true, :client_version, :platform, "
            ":ip_address, :now, :now, :available, :availability_reason)"
        ).bindparams(bindparam("capabilities", type_=JSONB), bindparam("skills", type_=JSONB))
        connection.execute(statement, {
            "worker_id": worker_id, "name": payload["name"], "status": status,
            "capabilities": payload["capabilities"], "skills": payload["capabilities"],
            "client_version": payload["client_version"], "platform": platform, "ip_address": ip_address, "now": now,
            "available": available, "availability_reason": availability_reason,
        })
    else:
        jobs = list(connection.execute(
            text(
                "SELECT id, status FROM jobs WHERE worker_id = :worker_id "
                "AND status IN ('assigned', 'running', 'cancelling') ORDER BY id"
            ), {"worker_id": worker_id}
        ).mappings())
        for job in jobs:
            if job["status"] == "assigned":
                drop_unstarted_job(connection, job["id"], now)
            else:
                interrupt_job(connection, job["id"], "Worker neu gestartet", now, config.max_attempts)
        connection.execute(
            text(
                "UPDATE workers SET client_version = :client_version, capabilities = :capabilities, "
                "platform = :platform, ip_address = :ip_address, last_seen = :now, online = true, "
                "client_available = :available, availability_reason = :availability_reason "
                "WHERE id = :worker_id"
            ).bindparams(bindparam("capabilities", type_=JSONB)),
            {
                "worker_id": worker_id, "client_version": payload["client_version"],
                "capabilities": payload["capabilities"], "platform": platform, "ip_address": ip_address, "now": now,
                "available": available, "availability_reason": availability_reason,
            },
        )
        if worker["platform"] != platform:
            connection.execute(
                text("DELETE FROM worker_share_reachability WHERE worker_id = :worker_id"),
                {"worker_id": worker_id},
            )
            connection.execute(
                text(
                    "DELETE FROM worker_fs_requests "
                    "WHERE worker_id = :worker_id AND purpose = 'share_check'"
                ),
                {"worker_id": worker_id},
            )

    row = connection.execute(
        text(
            "SELECT status, approved, availability_config, availability_revision "
            "FROM workers WHERE id = :worker_id"
        ), {"worker_id": worker_id}
    ).mappings().one()
    return {
        "worker_id": worker_id,
        "status": row["status"],
        "approved": row["approved"],
        "protocol": protocol_version,
        "poll_timeout_s": config.poll_timeout_s,
        "availability": {
            "config": _normalized_availability(row["availability_config"]),
            "revision": row["availability_revision"],
        },
    }


def touch_worker(
    connection: Connection,
    worker_id: str,
    now: datetime,
    available: bool = True,
    availability_reason: str = "",
) -> bool:
    """Refresh worker presence and release unstarted jobs while unavailable."""
    result = connection.execute(
        text(
            "UPDATE workers SET last_seen = :now, online = true, client_available = :available, "
            "availability_reason = :availability_reason WHERE id = :worker_id"
        ),
        {
            "worker_id": worker_id, "now": now, "available": available,
            "availability_reason": availability_reason[:200],
        },
    )
    if not result.rowcount:
        return False
    if not available:
        assigned_ids = connection.execute(
            text("SELECT id FROM jobs WHERE worker_id = :worker_id AND status = 'assigned' ORDER BY id"),
            {"worker_id": worker_id},
        ).scalars()
        for job_id in assigned_ids:
            drop_unstarted_job(connection, job_id, now)
    return True


def poll_commands(
    connection: Connection,
    worker_id: str,
    running: Sequence[str],
    availability_revision: int = -1,
    client_update: Mapping[str, str] | None = None,
    config: EngineConfig = EngineConfig(),
) -> dict[str, Any]:
    """Return jobs, worker state, and updates the client lacks."""
    worker = connection.execute(
        text(
            "SELECT status, approved, availability_config, availability_revision, client_version "
            "FROM workers WHERE id = :worker_id"
        ), {"worker_id": worker_id}
    ).mappings().one_or_none()
    if worker is None:
        return {"jobs": [], "cancel": []}

    job_rows = connection.execute(
        text(
            "SELECT j.id AS job_id, j.type_id, j.settings, a.id AS asset_id, a.name AS asset_name, a.metadata "
            "FROM jobs AS j LEFT JOIN job_assets AS ja ON ja.job_id = j.id "
            "LEFT JOIN assets AS a ON a.id = ja.asset_id "
            "WHERE j.worker_id = :worker_id AND j.status = 'assigned' ORDER BY j.id, a.id"
        ), {"worker_id": worker_id}
    ).mappings()
    jobs = []
    jobs_by_id = {}
    for row in job_rows:
        job = jobs_by_id.get(row["job_id"])
        if job is None:
            job = {
                "job_id": row["job_id"],
                "type_id": row["type_id"],
                "settings": row["settings"],
                "assets": [],
            }
            jobs_by_id[row["job_id"]] = job
            jobs.append(job)
        if row["asset_id"] is not None:
            job["assets"].append({
                "id": row["asset_id"],
                "name": row["asset_name"],
                "path": asset_file_path(row["metadata"] or {}),
                "metadata": row["metadata"] or {},
            })

    path_context = None
    if jobs:
        path_context = worker_path_context(connection, worker_id)
        platform, mappings = path_context
        sends_credentials = _sends_credentials(worker_id, platform)
        for index, job in enumerate(jobs):
            credentials = (
                credentials_for_paths(connection, _job_paths(job), include_shares=platform == "Linux")
                if sends_credentials else []
            )
            entry = job_for_worker(job, platform, mappings)
            if credentials:
                entry["credentials"] = credentials
            jobs[index] = entry

    cancelling = list(connection.execute(
        text("SELECT id FROM jobs WHERE worker_id = :worker_id AND status = 'cancelling' ORDER BY id"),
        {"worker_id": worker_id},
    ).scalars())
    running_ids = list(dict.fromkeys(running))
    active_rows = []
    if running_ids:
        active_rows = list(connection.execute(
            text("SELECT id, worker_id, status FROM jobs WHERE id IN :job_ids").bindparams(
                bindparam("job_ids", expanding=True)
            ), {"job_ids": running_ids}
        ).mappings())
    active_by_id = {row["id"]: row for row in active_rows}
    stale = [
        job_id for job_id in running_ids
        if job_id not in active_by_id
        or active_by_id[job_id]["worker_id"] != worker_id
        or active_by_id[job_id]["status"] not in ("running", "cancelling")
    ]
    response = {
        "jobs": jobs,
        "cancel": list(dict.fromkeys([*cancelling, *stale])),
        "status": worker["status"],
        "approved": worker["approved"],
    }
    if worker["availability_revision"] != availability_revision:
        response["availability"] = {
            "config": _normalized_availability(worker["availability_config"]),
            "revision": worker["availability_revision"],
        }
    if (
        client_update is not None
        and worker_id != "server-worker"
        and worker["client_version"] != client_update["version"]
    ):
        response["client_update"] = dict(client_update)
    if worker["approved"]:
        now = datetime.now(timezone.utc)
        fs_requests = take_fs_requests(connection, worker_id, now)
        scan_requests = take_scan_requests(connection, worker_id, now)
        if fs_requests:
            if path_context is None:
                path_context = worker_path_context(connection, worker_id)
            platform, mappings = path_context
            if _sends_credentials(worker_id, platform):
                for fs_request in fs_requests:
                    path = from_worker_path(fs_request["path"], platform, mappings)
                    credentials = credentials_for_paths(connection, [path], include_shares=platform == "Linux")
                    if credentials:
                        fs_request["credentials"] = credentials
            response["fs"] = fs_requests
        if scan_requests:
            if path_context is None:
                path_context = worker_path_context(connection, worker_id)
            platform, mappings = path_context
            response["scan"] = []
            for scan_request in scan_requests:
                worker_path = to_worker_path(scan_request["path"], platform, mappings)
                entry = {
                    **scan_request,
                    "path": scan_request["path"] if worker_path is None else worker_path,
                    "page_files": config.scan_page_files,
                    "heartbeat_s": max(1, config.scan_heartbeat_timeout_s // 3),
                }
                if _sends_credentials(worker_id, platform):
                    credentials = credentials_for_paths(
                        connection, [scan_request["path"]], include_shares=platform == "Linux"
                    )
                    if credentials:
                        entry["credentials"] = credentials
                response["scan"].append(entry)
    return response


def job_progress(
    connection: Connection,
    job_id: str,
    worker_id: str,
    progress: int | None,
    log: Sequence[str],
    done: float | None = None,
    rate: float | None = None,
    unit: str | None = None,
    eta_s: float | None = None,
) -> bool:
    """Record active job progress and return whether the worker should stop."""
    job = connection.execute(
        text("SELECT workflow_id, module_id, status, worker_id FROM jobs WHERE id = :job_id FOR UPDATE"),
        {"job_id": job_id},
    ).mappings().one_or_none()
    if job is None:
        raise JobNotFound(f"Job nicht gefunden: {job_id}")
    if job["worker_id"] != worker_id:
        raise JobWorkerMismatch(f"Job gehört einem anderen Worker: {job_id}")
    if job["status"] in active_job_statuses:
        if progress is not None:
            connection.execute(
                text("UPDATE jobs SET progress = :progress WHERE id = :job_id"),
                {"job_id": job_id, "progress": progress},
            )
        if any(value is not None for value in (done, rate, unit, eta_s)):
            connection.execute(
                text(
                    "INSERT INTO job_progress (job_id, done, rate, rate_unit, eta_s) "
                    "VALUES (:job_id, :done, :rate, :unit, :eta_s) "
                    "ON CONFLICT (job_id) DO UPDATE SET done = EXCLUDED.done, rate = EXCLUDED.rate, "
                    "rate_unit = EXCLUDED.rate_unit, eta_s = EXCLUDED.eta_s, updated_at = now()"
                ),
                {"job_id": job_id, "done": done, "rate": rate, "unit": unit, "eta_s": eta_s},
            )
        if log:
            connection.execute(
                text(
                    "INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) "
                    "VALUES (:workflow_id, :module_id, :job_id, 'info', :text)"
                ),
                [
                    {"workflow_id": job["workflow_id"], "module_id": job["module_id"],
                     "job_id": job_id, "text": message}
                    for message in log
                ],
            )
    return job["status"] in ("cancelling", *_terminal_job_statuses)
