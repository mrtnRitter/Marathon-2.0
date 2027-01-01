"""Transactional database operations for watchfolder scans."""

# IMPORTS
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
from typing import Any
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.modules.watchfolder.rules import WatchSettings, read_settings
from marathon.modules.watchfolder.scan import FileStat, KnownFile, plan_scan
from marathon.server.engine.flow import fail_asset
from marathon.server.engine.jobs import cancel_job

# CONFIG
watch_type_id = "watchfolder"
invalid_retry_s = 60.0

# FUNC
@dataclass(frozen=True)
class WatchClaim:
    """Claimed watchfolder module scheduled for one scan."""

    workflow_id: str
    module_id: str
    module_name: str
    settings: dict[str, Any]
    next_scan_at: datetime


def sync_watch_modules(connection: Connection, now: datetime) -> None:
    """Create state for active current watch modules and remove stale state."""
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(
        text(
            "INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) "
            "SELECT workflow.id, module.id, :now "
            "FROM workflows AS workflow "
            "JOIN workflow_modules AS module "
            "ON module.workflow_id = workflow.id AND module.version = workflow.current_version "
            "WHERE workflow.deleted_at IS NULL AND workflow.active AND module.type_id = :watch_type_id "
            "ON CONFLICT (workflow_id, module_id) DO NOTHING"
        ),
        {"now": now, "watch_type_id": watch_type_id},
    )
    connection.execute(
        text(
            "DELETE FROM watch_modules AS watched "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM workflows AS workflow "
            "JOIN workflow_modules AS module "
            "ON module.workflow_id = workflow.id AND module.version = workflow.current_version "
            "WHERE workflow.id = watched.workflow_id AND module.id = watched.module_id "
            "AND workflow.deleted_at IS NULL AND module.type_id = :watch_type_id)"
        ),
        {"watch_type_id": watch_type_id},
    )


def record_watch_error(
    connection: Connection,
    workflow_id: str,
    module_id: str,
    message: str,
    level: str = "warn",
) -> bool:
    """Store a changed watch error and append one corresponding log line."""
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    # Use database time because this API has no scan timestamp.
    connection.execute(
        text(
            "UPDATE watch_modules SET last_scan_at = now() "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id"
        ),
        {"workflow_id": workflow_id, "module_id": module_id},
    )
    changed = connection.execute(
        text(
            "UPDATE watch_modules SET last_error = :message "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id "
            "AND last_error IS DISTINCT FROM :message RETURNING 1"
        ),
        {"workflow_id": workflow_id, "module_id": module_id, "message": message},
    ).scalar_one_or_none()
    if changed is None:
        return False
    connection.execute(
        text(
            "INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) "
            "VALUES (:workflow_id, :module_id, NULL, :level, :text)"
        ),
        {"workflow_id": workflow_id, "module_id": module_id, "level": level, "text": message},
    )
    return True


def claim_due_modules(connection: Connection, now: datetime) -> list[WatchClaim]:
    """Lock and schedule due active watch modules, returning valid scan claims."""
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(text("SET LOCAL statement_timeout = '10s'"))
    rows = connection.execute(
        text(
            "SELECT watched.workflow_id, watched.module_id, module.name, module.settings "
            "FROM watch_modules AS watched "
            "JOIN workflows AS workflow ON workflow.id = watched.workflow_id "
            "JOIN workflow_modules AS module "
            "ON module.workflow_id = workflow.id AND module.version = workflow.current_version "
            "AND module.id = watched.module_id "
            "WHERE watched.next_scan_at <= :now AND workflow.deleted_at IS NULL "
            "AND workflow.active AND NOT workflow.schedule_waiting "
            "AND module.type_id = :watch_type_id "
            "ORDER BY watched.workflow_id, watched.module_id "
            "FOR UPDATE OF watched SKIP LOCKED"
        ),
        {"now": now, "watch_type_id": watch_type_id},
    ).mappings().all()

    claims = []
    for row in rows:
        try:
            settings = read_settings(row["settings"])
        except ValueError as error:
            next_scan_at = now + timedelta(seconds=invalid_retry_s)
            connection.execute(
                text(
                    "UPDATE watch_modules SET next_scan_at = :next_scan_at "
                    "WHERE workflow_id = :workflow_id AND module_id = :module_id"
                ),
                {
                    "workflow_id": row["workflow_id"],
                    "module_id": row["module_id"],
                    "next_scan_at": next_scan_at,
                },
            )
            record_watch_error(
                connection,
                row["workflow_id"],
                row["module_id"],
                str(error),
                "error",
            )
            continue

        next_scan_at = now + timedelta(seconds=settings.wait_s)
        connection.execute(
            text(
                "UPDATE watch_modules SET next_scan_at = :next_scan_at "
                "WHERE workflow_id = :workflow_id AND module_id = :module_id"
            ),
            {
                "workflow_id": row["workflow_id"],
                "module_id": row["module_id"],
                "next_scan_at": next_scan_at,
            },
        )
        claims.append(
            WatchClaim(
                row["workflow_id"],
                row["module_id"],
                row["name"],
                row["settings"],
                next_scan_at,
            )
        )
    return claims



def _validated_scan_context(
    connection: Connection, claim: WatchClaim
) -> tuple[Mapping[str, Any], WatchSettings] | None:
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    watched = connection.execute(
        text(
            "SELECT next_scan_at, last_error FROM watch_modules "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id FOR UPDATE"
        ),
        {"workflow_id": claim.workflow_id, "module_id": claim.module_id},
    ).mappings().one_or_none()
    if watched is None or watched["next_scan_at"] != claim.next_scan_at:
        return None

    current_module = connection.execute(
        text(
            "SELECT workflow.active, module.type_id, module.settings "
            "FROM workflows AS workflow "
            "JOIN workflow_modules AS module "
            "ON module.workflow_id = workflow.id AND module.version = workflow.current_version "
            "WHERE workflow.id = :workflow_id AND workflow.deleted_at IS NULL "
            "AND module.id = :module_id FOR SHARE OF workflow"
        ),
        {"workflow_id": claim.workflow_id, "module_id": claim.module_id},
    ).mappings().one_or_none()
    if (
        current_module is None
        or not current_module["active"]
        or current_module["type_id"] != watch_type_id
        or current_module["settings"] != claim.settings
    ):
        return None
    return watched, read_settings(claim.settings)


def _apply_scan_file(
    connection: Connection,
    claim: WatchClaim,
    scan_no: int,
    path: str,
    file: FileStat,
    previous_row: Mapping[str, Any] | None,
    scanned_at: datetime,
    settings: WatchSettings,
) -> str | None:
    if previous_row is not None and previous_row["last_scan_no"] == scan_no:
        return None

    known = {}
    if previous_row is not None:
        known[path] = KnownFile(
            previous_row["size"],
            previous_row["mtime_ns"],
            previous_row["stable_since"],
            previous_row["asset_id"],
            previous_row["missing_since"],
            previous_row["retention_purged"],
        )
    plan = plan_scan(known, {path: file}, scanned_at, settings.wait_s)
    for deleted_path in plan.deletes:
        connection.execute(
            text(
                "DELETE FROM watch_files WHERE workflow_id = :workflow_id "
                "AND module_id = :module_id AND path = :path"
            ),
            {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "path": deleted_path},
        )

    if path in plan.replaced:
        replaced_asset_id = previous_row["asset_id"]
        active_jobs = connection.execute(
            text(
                "SELECT jobs.id FROM job_assets "
                "JOIN jobs ON jobs.id = job_assets.job_id "
                "WHERE job_assets.asset_id = :asset_id AND job_assets.outcome IS NULL "
                "AND jobs.status IN ('assigned', 'running', 'cancelling') ORDER BY jobs.id"
            ),
            {"asset_id": replaced_asset_id},
        ).mappings().all()
        message = "Quelldatei kann nicht mehr zugeordnet werden"
        for job in active_jobs:
            cancel_job(connection, job["id"], message, scanned_at)
        asset_status = connection.execute(
            text("SELECT status FROM assets WHERE id = :asset_id FOR UPDATE"),
            {"asset_id": replaced_asset_id},
        ).scalar_one_or_none()
        if asset_status in {"pending", "in_progress", "on_hold"}:
            fail_asset(connection, replaced_asset_id, message)

    upsert = text(
        "INSERT INTO watch_files "
        "(workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id, missing_since, retention_purged, last_scan_no) "
        "VALUES (:workflow_id, :module_id, :path, :size, :mtime_ns, :stable_since, :asset_id, :missing_since, :retention_purged, :scan_no) "
        "ON CONFLICT (workflow_id, module_id, path) DO UPDATE SET "
        "size = EXCLUDED.size, mtime_ns = EXCLUDED.mtime_ns, stable_since = EXCLUDED.stable_since, "
        "asset_id = EXCLUDED.asset_id, missing_since = EXCLUDED.missing_since, "
        "retention_purged = EXCLUDED.retention_purged, last_scan_no = EXCLUDED.last_scan_no"
    )
    for upsert_path, known_file in plan.upserts.items():
        connection.execute(
            upsert,
            {
                "workflow_id": claim.workflow_id,
                "module_id": claim.module_id,
                "path": upsert_path,
                "size": known_file.size,
                "mtime_ns": known_file.mtime_ns,
                "stable_since": known_file.stable_since,
                "asset_id": known_file.asset_id,
                "missing_since": known_file.missing_since,
                "retention_purged": known_file.retention_purged,
                "scan_no": scan_no,
            },
        )
    if path not in plan.upserts:
        connection.execute(
            text(
                "UPDATE watch_files SET last_scan_no = :scan_no "
                "WHERE workflow_id = :workflow_id AND module_id = :module_id AND path = :path"
            ),
            {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "path": path, "scan_no": scan_no},
        )

    if path not in plan.ready:
        return None

    name = os.path.basename(path)
    asset_id = f"as-{uuid4().hex[:12]}"
    metadata = {
        "source_path": path,
        "size": str(file.size),
        "mtime": datetime.fromtimestamp(file.mtime_ns / 1_000_000_000, timezone.utc).isoformat(),
    }
    asset_insert = text(
        "INSERT INTO assets "
        "(id, workflow_id, name, status, current_module_id, step_status, list_position, metadata, locality_worker_id) "
        "VALUES (:id, :workflow_id, :name, 'pending', :module_id, NULL, "
        "(SELECT COALESCE(MAX(list_position), 0) + 1 FROM assets WHERE workflow_id = :workflow_id), "
        ":metadata, :locality_worker_id)"
    ).bindparams(bindparam("metadata", type_=JSONB()))
    connection.execute(
        asset_insert,
        {
            "id": asset_id,
            "workflow_id": claim.workflow_id,
            "name": name,
            "module_id": claim.module_id,
            "metadata": metadata,
            "locality_worker_id": settings.worker_id,
        },
    )
    connection.execute(
        text(
            "INSERT INTO asset_history (asset_id, module_id, kind, text) "
            "VALUES (:asset_id, :module_id, 'info', :text)"
        ),
        {
            "asset_id": asset_id,
            "module_id": claim.module_id,
            "text": f"Vom Watchfolder „{claim.module_name}“ übernommen: {path}",
        },
    )
    connection.execute(
        text(
            "INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) "
            "VALUES (:workflow_id, :module_id, NULL, 'info', :text)"
        ),
        {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "text": f"Neue Datei: {name}"},
    )
    updated_path = connection.execute(
        text(
            "UPDATE watch_files SET asset_id = :asset_id, last_scan_no = :scan_no "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id AND path = :path "
            "AND asset_id IS NULL AND retention_purged = false RETURNING path"
        ),
        {
            "asset_id": asset_id,
            "scan_no": scan_no,
            "workflow_id": claim.workflow_id,
            "module_id": claim.module_id,
            "path": path,
        },
    ).scalar_one_or_none()
    if updated_path != path:
        raise RuntimeError(f"Watchfolder-Datei wurde bereits übernommen: {path}")
    return asset_id


def _apply_scan_page_locked(
    connection: Connection,
    claim: WatchClaim,
    scan_no: int,
    listing: Mapping[str, FileStat],
    scanned_at: datetime,
    settings: WatchSettings,
) -> list[str]:
    asset_ids = []
    for path, file in listing.items():
        previous_row = connection.execute(
            text(
                "SELECT path, size, mtime_ns, stable_since, asset_id, missing_since, retention_purged, last_scan_no "
                "FROM watch_files WHERE workflow_id = :workflow_id AND module_id = :module_id AND path = :path"
            ),
            {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "path": path},
        ).mappings().one_or_none()
        asset_id = _apply_scan_file(
            connection, claim, scan_no, path, file, previous_row, scanned_at, settings
        )
        if asset_id is not None:
            asset_ids.append(asset_id)

    connection.execute(
        text(
            "UPDATE watch_modules SET run_new_count = run_new_count + :count "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id"
        ),
        {"count": len(asset_ids), "workflow_id": claim.workflow_id, "module_id": claim.module_id},
    )
    return asset_ids


def apply_scan_page(
    connection: Connection,
    claim: WatchClaim,
    scan_no: int,
    listing: Mapping[str, FileStat],
    scanned_at: datetime,
) -> int:
    """Apply one accepted scan page and return the number of new assets."""
    context = _validated_scan_context(connection, claim)
    if context is None:
        return 0
    _, settings = context
    return len(_apply_scan_page_locked(connection, claim, scan_no, listing, scanned_at, settings))


def finish_scan(
    connection: Connection, claim: WatchClaim, scan_no: int, scanned_at: datetime
) -> str | None:
    """Finalize a scan and return any recovery message for the caller to log."""
    context = _validated_scan_context(connection, claim)
    if context is None:
        return None
    watched, settings = context
    unseen_rows = connection.execute(
        text(
            "SELECT path, asset_id, missing_since, retention_purged FROM watch_files "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id "
            "AND last_scan_no IS DISTINCT FROM :scan_no"
        ),
        {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "scan_no": scan_no},
    ).mappings().all()
    for row in unseen_rows:
        if row["asset_id"] is None and not row["retention_purged"]:
            connection.execute(
                text(
                    "DELETE FROM watch_files WHERE workflow_id = :workflow_id "
                    "AND module_id = :module_id AND path = :path"
                ),
                {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "path": row["path"]},
            )
        elif row["missing_since"] is None:
            connection.execute(
                text(
                    "UPDATE watch_files SET missing_since = :scanned_at "
                    "WHERE workflow_id = :workflow_id AND module_id = :module_id AND path = :path"
                ),
                {
                    "scanned_at": scanned_at,
                    "workflow_id": claim.workflow_id,
                    "module_id": claim.module_id,
                    "path": row["path"],
                },
            )

    recovery_message = None
    if watched["last_error"] is not None:
        recovery_message = f"Ordner wieder erreichbar: {settings.path}"
    connection.execute(
        text(
            "UPDATE watch_modules SET last_new_count = run_new_count, run_new_count = 0, "
            "last_scan_at = :scanned_at, last_error = NULL "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id"
        ),
        {"scanned_at": scanned_at, "workflow_id": claim.workflow_id, "module_id": claim.module_id},
    )
    return recovery_message


def close_aborted_scan(connection: Connection, workflow_id: str, module_id: str) -> None:
    """Publish the assets counted so far without marking any file missing."""
    connection.execute(text("SET LOCAL lock_timeout = '5s'"))
    connection.execute(
        text(
            "UPDATE watch_modules SET last_new_count = run_new_count, run_new_count = 0 "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id"
        ),
        {"workflow_id": workflow_id, "module_id": module_id},
    )


def apply_scan(
    connection: Connection,
    claim: WatchClaim,
    listing: Mapping[str, FileStat],
    scanned_at: datetime,
) -> list[str] | None:
    """Apply and finish one whole scan, preserving the legacy asset-ID result."""
    context = _validated_scan_context(connection, claim)
    if context is None:
        return None
    scan_no = connection.execute(
        text(
            "SELECT COALESCE(MIN(last_scan_no) FILTER (WHERE last_scan_no < 0), 0) - 1 "
            "FROM watch_files WHERE workflow_id = :workflow_id AND module_id = :module_id"
        ),
        {"workflow_id": claim.workflow_id, "module_id": claim.module_id},
    ).scalar_one()
    existing_asset_ids = set(
        connection.execute(
            text(
                "SELECT asset_id FROM watch_files WHERE workflow_id = :workflow_id "
                "AND module_id = :module_id AND asset_id IS NOT NULL"
            ),
            {"workflow_id": claim.workflow_id, "module_id": claim.module_id},
        ).scalars()
    )
    new_count = apply_scan_page(connection, claim, scan_no, listing, scanned_at)
    page_assets = connection.execute(
        text(
            "SELECT asset_id FROM watch_files WHERE workflow_id = :workflow_id "
            "AND module_id = :module_id AND last_scan_no = :scan_no "
            "AND asset_id IS NOT NULL ORDER BY path"
        ),
        {"workflow_id": claim.workflow_id, "module_id": claim.module_id, "scan_no": scan_no},
    ).scalars().all()
    asset_ids = [asset_id for asset_id in page_assets if asset_id not in existing_asset_ids]
    if len(asset_ids) != new_count:
        raise RuntimeError("Watchfolder-Seitenergebnis stimmt nicht mit neuen Assets überein")
    recovery_message = finish_scan(connection, claim, scan_no, scanned_at)
    if recovery_message is not None:
        connection.execute(
            text(
                "INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) "
                "VALUES (:workflow_id, :module_id, NULL, 'info', :text)"
            ),
            {
                "workflow_id": claim.workflow_id,
                "module_id": claim.module_id,
                "text": recovery_message,
            },
        )
    return asset_ids
