"""Read-only queries for workflow, module, and asset detail views."""

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from sqlalchemy import Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import Connection

from marathon.server.auth.sessions import AuthUser
from marathon.server.db.object_access import access_filter_sql
from marathon.server.db.queries import list_assets, list_workers


def get_graph(
    connection: Connection,
    workflow_id: str,
    user: AuthUser | None = None,
) -> dict[str, Any] | None:
    """Return the current workflow graph at module-type level, or None."""
    workflow = connection.execute(text(
        "SELECT id, current_version AS version, counters_since FROM workflows "
        "WHERE id = :workflow_id AND deleted_at IS NULL"
    ), {"workflow_id": workflow_id}).mappings().one_or_none()
    if workflow is None:
        return None

    version = workflow["version"]
    module_rows = connection.execute(text(
        "SELECT module.id, module.type_id, module.name, module.description, "
        "module.position_x, module.position_y, module.settings, module.locked, "
        "preset.id AS preset_id, preset.name AS preset_name, "
        "preset_revision.revision AS preset_revision, preset.revision AS current_revision, "
        "preset_revision.locked_keys AS preset_locked_keys, "
        "preset_revision.hidden_keys AS preset_hidden_keys, "
        "preset.is_standard AS preset_is_standard, preset.deleted_at IS NOT NULL AS preset_deleted "
        "FROM workflow_modules AS module "
        "LEFT JOIN presets AS preset "
        "ON preset.id = module.settings->'_preset'->>'id' "
        "LEFT JOIN preset_revisions AS preset_revision "
        "ON preset_revision.preset_id = preset.id "
        "AND preset_revision.revision = CASE "
        "WHEN jsonb_typeof(module.settings->'_preset'->'revision') = 'number' "
        "AND (module.settings->'_preset'->>'revision') ~ '^[1-9][0-9]*$' "
        "THEN (module.settings->'_preset'->>'revision')::numeric END "
        "WHERE module.workflow_id = :workflow_id AND module.version = :version ORDER BY module.id"
    ), {"workflow_id": workflow_id, "version": version}).mappings().all()
    counter_rows = connection.execute(text("""
        SELECT runtime.id,
               (SELECT COUNT(*) FROM assets AS asset
                WHERE asset.workflow_id = runtime.workflow_id
                  AND asset.current_module_id = runtime.id AND asset.step_status = 'waiting') AS waiting,
               (SELECT COUNT(*) FROM assets AS asset
                WHERE asset.workflow_id = runtime.workflow_id
                  AND asset.current_module_id = runtime.id AND asset.step_status = 'running') AS running,
               (SELECT COUNT(*) FROM assets AS asset
                WHERE asset.workflow_id = runtime.workflow_id
                  AND asset.current_module_id = runtime.id AND asset.status = 'failed'
                  AND (workflow.counters_since IS NULL OR asset.updated_at >= workflow.counters_since)) AS failed,
               watch_counters.new_count AS new,
               GREATEST((SELECT COUNT(*) FROM watch_files AS watch_file
                         JOIN assets AS discovered_asset ON discovered_asset.id = watch_file.asset_id
                         WHERE watch_file.workflow_id = runtime.workflow_id
                           AND watch_file.module_id = runtime.id
                           AND (workflow.counters_since IS NULL OR discovered_asset.created_at >= workflow.counters_since))
                        - watch_counters.new_count, 0) AS discovered
        FROM workflow_modules AS runtime
        JOIN workflows AS workflow ON workflow.id = runtime.workflow_id
        LEFT JOIN watch_modules AS watch_module ON watch_module.workflow_id = runtime.workflow_id
                                                AND watch_module.module_id = runtime.id
        LEFT JOIN LATERAL (
            SELECT CASE WHEN runtime.type_id = 'watchfolder'
                             AND (workflow.counters_since IS NULL OR watch_module.last_scan_at >= workflow.counters_since)
                        THEN COALESCE(watch_module.last_new_count, 0) ELSE 0 END
                   + CASE WHEN runtime.type_id = 'watchfolder' THEN COALESCE(watch_module.run_new_count, 0) ELSE 0 END
                   AS new_count
        ) AS watch_counters ON TRUE
        WHERE runtime.workflow_id = :workflow_id AND runtime.version = :version
        ORDER BY runtime.id
    """), {"workflow_id": workflow_id, "version": version}).mappings()
    counters_by_module = {row["id"]: dict(row) for row in counter_rows}
    done_rows = connection.execute(text("""
        SELECT runtime.id, COUNT(*) AS done
        FROM workflow_modules AS runtime
        JOIN jobs AS job ON job.workflow_id = runtime.workflow_id AND job.module_id = runtime.id
        JOIN job_assets AS job_asset ON job_asset.job_id = job.id
        JOIN workflows AS workflow ON workflow.id = runtime.workflow_id
        WHERE runtime.workflow_id = :workflow_id AND runtime.version = :version
          AND job_asset.outcome = 'result'
          AND (job_asset.output_id IS NULL OR job_asset.output_id <> 'error')
          AND (workflow.counters_since IS NULL OR job_asset.finished_at >= workflow.counters_since)
        GROUP BY runtime.id
    """), {"workflow_id": workflow_id, "version": version}).mappings()
    for row in done_rows:
        counters_by_module.setdefault(row["id"], {})["done"] = row["done"]

    output_counter_rows = connection.execute(text("""
        SELECT asset.origin_module_id AS module_id, asset.origin_output_id AS output_id, COUNT(*) AS count
        FROM assets AS asset
        JOIN workflow_modules AS runtime
          ON runtime.workflow_id = asset.workflow_id
         AND runtime.version = :version
         AND runtime.id = asset.origin_module_id
        WHERE asset.workflow_id = :workflow_id
          AND asset.origin_output_id IS NOT NULL
          AND (CAST(:counters_since AS timestamptz) IS NULL OR asset.created_at >= :counters_since)
        GROUP BY asset.origin_module_id, asset.origin_output_id
    """), {
        "workflow_id": workflow_id,
        "version": version,
        "counters_since": workflow["counters_since"],
    }).mappings()
    for row in output_counter_rows:
        counters_by_module.setdefault(row["module_id"], {}).setdefault("outputs", {})[
            row["output_id"]
        ] = row["count"]

    modules = []
    for row in module_rows:
        counters = counters_by_module.get(row["id"], {})
        preset = None
        if row["preset_id"] is not None and row["preset_revision"] is not None:
            preset = {
                "id": row["preset_id"],
                "name": row["preset_name"],
                "revision": row["preset_revision"],
                "current_revision": row["current_revision"],
                "locked_keys": row["preset_locked_keys"],
                "hidden_keys": row["preset_hidden_keys"],
                "is_standard": row["preset_is_standard"],
                "deleted": row["preset_deleted"],
            }
        modules.append({
            "id": row["id"],
            "type_id": row["type_id"],
            "name": row["name"],
            "description": row["description"],
            "position": {"x": row["position_x"], "y": row["position_y"]},
            "settings": row["settings"],
            "locked": row["locked"],
            "preset": preset,
            "counters": {
                key: counters.get(key, 0) or 0
                for key in ("waiting", "running", "done", "failed", "discovered", "new")
            } | {"outputs": counters.get("outputs", {})},
        })
    connection_rows = connection.execute(text(
        "SELECT source_module_id, source_output_id, target_module_id FROM workflow_connections "
        "WHERE workflow_id = :workflow_id AND version = :version "
        "ORDER BY source_module_id, source_output_id, target_module_id"
    ), {"workflow_id": workflow_id, "version": version}).mappings()
    connections = [{
        "id": f"{workflow_id}-{row['source_module_id']}-{row['source_output_id']}",
        "source_module_id": row["source_module_id"],
        "source_output_id": row["source_output_id"],
        "target_module_id": row["target_module_id"],
    } for row in connection_rows]
    return {"workflow_id": workflow["id"], "version": version, "modules": modules, "connections": connections}


def get_workflow_progress(
    connection: Connection,
    workflow_id: str,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Return active per-module progress for a workflow, or None when missing."""
    workflow = connection.execute(text(
        "SELECT id, current_version FROM workflows "
        "WHERE id = :workflow_id AND deleted_at IS NULL"
    ), {"workflow_id": workflow_id}).mappings().one_or_none()
    if workflow is None:
        return None

    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    version = workflow["current_version"]
    modules: dict[str, dict[str, Any]] = {}

    job_rows = connection.execute(text("""
        SELECT job.module_id, COUNT(*) AS running,
               AVG(progress.done) AS done, AVG(progress.rate) AS rate,
               (array_agg(progress.rate_unit ORDER BY progress.updated_at DESC, job.id DESC)
                FILTER (WHERE progress.job_id IS NOT NULL))[1] AS unit,
               MAX(progress.eta_s) AS eta_s,
               COUNT(progress.job_id) AS progress_count
        FROM jobs AS job
        LEFT JOIN job_progress AS progress ON progress.job_id = job.id
        WHERE job.workflow_id = :workflow_id
          AND job.status IN ('assigned', 'running', 'cancelling')
        GROUP BY job.module_id
    """), {"workflow_id": workflow_id}).mappings()
    for row in job_rows:
        modules[row["module_id"]] = {
            "kind": "job",
            "running": row["running"],
            "done": row["done"] if row["progress_count"] else None,
            "rate": row["rate"] if row["progress_count"] else None,
            "unit": row["unit"] if row["progress_count"] else None,
            "eta_s": row["eta_s"] if row["progress_count"] else None,
        }

    wait_rows = connection.execute(text("""
        SELECT asset.current_module_id AS module_id, COUNT(*) AS running,
               MIN(asset.wait_until) AS earliest_wait_until,
               module.settings->>'wait_s' AS wait_s
        FROM assets AS asset
        JOIN workflow_modules AS module
          ON module.workflow_id = asset.workflow_id
         AND module.version = :version
         AND module.id = asset.current_module_id
         AND module.type_id = 'wait'
        WHERE asset.workflow_id = :workflow_id
          AND asset.status = 'in_progress'
          AND asset.step_status = 'running'
          AND asset.wait_until IS NOT NULL
        GROUP BY asset.current_module_id, module.settings
    """), {"workflow_id": workflow_id, "version": version}).mappings()
    for row in wait_rows:
        wait_s = float(row["wait_s"] or 60)
        if wait_s <= 0:
            wait_s = 60
        remaining_s = max(0.0, (row["earliest_wait_until"] - current_time).total_seconds())
        modules.setdefault(row["module_id"], {
            "kind": "wait",
            "running": row["running"],
            "remaining_s": remaining_s,
            "done": min(1.0, max(0.0, 1 - remaining_s / wait_s)),
        })

    scan_rows = connection.execute(text("""
        SELECT module_id, GREATEST(0, EXTRACT(EPOCH FROM (:now - MIN(picked_at)))) AS elapsed_s
        FROM worker_scan_requests
        WHERE workflow_id = :workflow_id
          AND scan_state = 'running'
          AND picked_at IS NOT NULL
        GROUP BY module_id
    """), {"workflow_id": workflow_id, "now": current_time}).mappings()
    for row in scan_rows:
        modules.setdefault(row["module_id"], {
            "kind": "scan", "elapsed_s": float(row["elapsed_s"]),
        })
    return {"modules": modules}


def _window_start(window: str, counters_since: datetime | None, now: datetime) -> datetime | None:
    """Resolve an activity window to its inclusive beginning."""
    if window == "start":
        return counters_since
    window_seconds = {"day": 86400, "hour": 3600, "minute": 60}[window]
    return now - timedelta(seconds=window_seconds)


def _module_assets(
    all_assets: list[dict[str, Any]], module_id: str, start: datetime | None
) -> list[dict[str, Any]]:
    """Select assets currently at a module under its terminal-asset window rule."""
    return [
        asset for asset in all_assets
        if asset["current_module_id"] == module_id
        and (
            asset["status"] not in {"done", "failed"}
            or start is None
            or asset["updated_at"] >= start
        )
    ]


def _module_jobs(
    connection: Connection,
    workflow_id: str,
    module_id: str,
    asset_ids: list[str],
    start: datetime | None,
) -> list[dict[str, Any]]:
    """Select module jobs for the given assets and inclusive time window."""
    if not asset_ids:
        return []
    rows = connection.execute(text("""
        SELECT job.id, job.module_id, job.status, worker.name AS worker, worker.id AS worker_id,
               job.attempt, job.progress,
               array_agg(job_asset.asset_id ORDER BY job_asset.asset_id) AS asset_ids,
               CASE WHEN job.status IN ('assigned', 'running', 'cancelling')
                    THEN progress.rate
                    WHEN job.status IN ('succeeded', 'failed', 'cancelled', 'interrupted')
                    THEN completed_rate.rate END AS rate,
               CASE WHEN job.status IN ('assigned', 'running', 'cancelling')
                    THEN progress.rate_unit
                    WHEN job.status IN ('succeeded', 'failed', 'cancelled', 'interrupted')
                    THEN completed_rate.rate_unit END AS unit
        FROM jobs AS job
        JOIN job_assets AS job_asset ON job_asset.job_id = job.id
        JOIN assets AS asset ON asset.id = job_asset.asset_id
        LEFT JOIN workers AS worker ON worker.id = job.worker_id
        LEFT JOIN job_progress AS progress ON progress.job_id = job.id
        LEFT JOIN LATERAL (
            SELECT AVG(rate) AS rate,
                   (array_agg(rate_unit ORDER BY finished_at DESC NULLS LAST, asset_id DESC)
                    FILTER (WHERE rate_unit IS NOT NULL))[1] AS rate_unit
            FROM job_assets AS rated_asset
            WHERE rated_asset.job_id = job.id
        ) AS completed_rate ON true
        WHERE job.workflow_id = :workflow_id AND job.module_id = :module_id
          AND asset.workflow_id = :workflow_id AND asset.current_module_id = :module_id
          AND job_asset.asset_id = ANY(:asset_ids)
          AND (job.status NOT IN ('succeeded', 'failed', 'cancelled', 'interrupted')
               OR CAST(:window_start AS timestamptz) IS NULL
               OR COALESCE(job.finished_at, job.created_at) >= CAST(:window_start AS timestamptz))
        GROUP BY job.id, job.module_id, job.status, worker.name, worker.id,
                 job.attempt, job.progress, job.created_at,
                 progress.rate, progress.rate_unit, completed_rate.rate, completed_rate.rate_unit
        ORDER BY job.created_at, job.id
    """).bindparams(bindparam("asset_ids", type_=ARRAY(Text())),), {
        "workflow_id": workflow_id, "module_id": module_id,
        "asset_ids": asset_ids, "window_start": start,
    }).mappings()
    return [dict(row) for row in rows]


def get_module_activity(
    connection: Connection,
    workflow_id: str,
    module_id: str,
    user: AuthUser | None = None,
    window: str = "start",
    windows: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """Return current module activity and rates, or None when the module is missing."""
    now = datetime.now(timezone.utc)
    module = connection.execute(text(
        "SELECT workflow.current_version AS version, workflow.counters_since "
        "FROM workflows AS workflow "
        "JOIN workflow_modules AS module ON module.workflow_id = workflow.id "
        "AND module.version = workflow.current_version "
        "WHERE workflow.id = :workflow_id AND workflow.deleted_at IS NULL AND module.id = :module_id"
    ), {"workflow_id": workflow_id, "module_id": module_id}).mappings().one_or_none()
    if module is None:
        return None

    selected_windows = {name: (windows or {}).get(name, window) for name in ("jobs", "assets", "workers", "logs")}
    starts = {
        name: _window_start(selected_window, module["counters_since"], now)
        for name, selected_window in selected_windows.items()
    }
    all_assets = list_assets(connection, workflow_id=workflow_id, user=user)
    assets = _module_assets(all_assets, module_id, starts["assets"])
    asset_ids = [asset["id"] for asset in assets]
    jobs_asset_ids = [
        asset["id"] for asset in _module_assets(all_assets, module_id, starts["jobs"])
    ]
    jobs = _module_jobs(connection, workflow_id, module_id, jobs_asset_ids, starts["jobs"])
    worker_jobs = (
        jobs if starts["workers"] == starts["jobs"]
        else _module_jobs(
            connection, workflow_id, module_id,
            [asset["id"] for asset in _module_assets(all_assets, module_id, starts["workers"])],
            starts["workers"],
        )
    )
    worker_ids = {job["worker_id"] for job in worker_jobs if job["worker_id"] is not None}
    workers = [worker for worker in list_workers(connection) if worker["id"] in worker_ids]
    for job in jobs:
        job.pop("worker_id")

    if asset_ids:
        rate_rows = connection.execute(text("""
            SELECT DISTINCT ON (job_asset.asset_id)
                   job_asset.asset_id, job_asset.rate, job_asset.rate_unit
            FROM job_assets AS job_asset
            JOIN jobs AS job ON job.id = job_asset.job_id
            WHERE job.workflow_id = :workflow_id AND job.module_id = :module_id
              AND job_asset.asset_id = ANY(:asset_ids)
              AND job_asset.outcome = 'result'
            ORDER BY job_asset.asset_id, job_asset.finished_at DESC NULLS LAST,
                     job.finished_at DESC NULLS LAST, job.id DESC
        """).bindparams(bindparam("asset_ids", type_=ARRAY(Text())),), {
            "workflow_id": workflow_id, "module_id": module_id, "asset_ids": asset_ids,
        }).mappings()
        asset_rates = {row["asset_id"]: (row["rate"], row["rate_unit"]) for row in rate_rows}
    else:
        asset_rates = {}
    for asset in assets:
        asset["rate"], asset["unit"] = asset_rates.get(asset["id"], (None, None))

    if worker_ids:
        rate_rows = connection.execute(text("""
            SELECT job.worker_id, AVG(job_asset.rate) AS avg_rate,
                   (array_agg(job_asset.rate_unit
                              ORDER BY COALESCE(job_asset.finished_at, job.finished_at, job.created_at) DESC,
                                       job.id DESC)
                    FILTER (WHERE job_asset.rate_unit IS NOT NULL))[1] AS unit
            FROM jobs AS job
            JOIN job_assets AS job_asset ON job_asset.job_id = job.id
            WHERE job.workflow_id = :workflow_id AND job.module_id = :module_id
              AND job.worker_id = ANY(:worker_ids)
              AND job_asset.rate IS NOT NULL
              AND (CAST(:window_start AS timestamptz) IS NULL OR
                   COALESCE(job_asset.finished_at, job.finished_at, job.created_at) >=
                   CAST(:window_start AS timestamptz))
            GROUP BY job.worker_id
        """).bindparams(bindparam("worker_ids", type_=ARRAY(Text())),), {
            "workflow_id": workflow_id, "module_id": module_id,
            "worker_ids": list(worker_ids), "window_start": starts["workers"],
        }).mappings()
        worker_rates = {row["worker_id"]: (row["avg_rate"], row["unit"]) for row in rate_rows}
    else:
        worker_rates = {}
    for worker in workers:
        worker["avg_rate"], worker["unit"] = worker_rates.get(worker["id"], (None, None))

    rows = connection.execute(text(
        "SELECT ts, level, text, asset, worker FROM ("
        "SELECT log.id, log.ts, log.level, log.text, asset.name AS asset, worker.name AS worker "
        "FROM log_lines AS log LEFT JOIN assets AS asset ON asset.id = log.asset_id "
        "LEFT JOIN jobs AS job ON job.id = log.job_id "
        "LEFT JOIN workers AS worker ON worker.id = job.worker_id "
        "WHERE log.workflow_id = :workflow_id AND log.module_id = :module_id "
        "AND log.level IN ('warn', 'error') "
        "AND (CAST(:window_start AS timestamptz) IS NULL OR log.ts >= CAST(:window_start AS timestamptz)) "
        "ORDER BY log.ts DESC, log.id DESC LIMIT 500"
        ") AS recent_logs ORDER BY ts, id"
    ), {
        "workflow_id": workflow_id, "module_id": module_id, "window_start": starts["logs"],
    }).mappings()
    logs = [dict(row) for row in rows]
    return {"jobs": jobs, "assets": assets, "workers": workers, "logs": logs}

def _duration_seconds(
    status: str, started_at: datetime | None, finished_at: datetime | None, now: datetime
) -> int:
    """Return a non-negative whole-second duration for a started job."""
    if status == "open" or started_at is None:
        return 0
    if finished_at is not None:
        end = finished_at
    elif status == "assigned":
        end = now
    else:
        return 0
    return max(0, int((end - started_at).total_seconds()))


def _output_label(outputs: Any, output_id: str | None) -> str | None:
    """Resolve an output id to its label, retaining unknown ids as fallback."""
    if output_id is None:
        return None
    if isinstance(outputs, list):
        for output in outputs:
            if isinstance(output, dict) and output.get("id") == output_id:
                return output.get("label", output_id)
    return output_id



def get_asset_detail(
    connection: Connection,
    asset_id: str,
    now: datetime | None = None,
    user: AuthUser | None = None,
) -> dict[str, Any] | None:
    """Return an accessible asset with its timeline, messages, and logs, or None."""
    access_filter, parameters = access_filter_sql(user, "workflow", "workflow")
    parameters["asset_id"] = asset_id
    asset_row = connection.execute(text(
        "SELECT asset.id, asset.workflow_id, asset.name, asset.status, asset.current_module_id, "
        "module.name AS current_module, asset.step_status, asset.updated_at, asset.created_at, asset.metadata "
        "FROM assets AS asset JOIN workflows AS workflow ON workflow.id = asset.workflow_id "
        "LEFT JOIN workflow_modules AS module ON module.workflow_id = asset.workflow_id "
        "AND module.version = workflow.current_version AND module.id = asset.current_module_id "
        f"WHERE asset.id = :asset_id AND {access_filter}"
    ), parameters).mappings().one_or_none()
    if asset_row is None:
        return None
    detail = dict(asset_row)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)

    timeline_rows = list(connection.execute(text(
        "SELECT job.module_id, COALESCE(module.name, job.module_id) AS module_name, job.id AS job_id, "
        "job.status, job.attempt, job.worker_id, worker.name AS worker, job_asset.output_id, module_type.outputs, "
        "job.created_at, job.started_at, job.finished_at "
        "FROM job_assets AS job_asset JOIN jobs AS job ON job.id = job_asset.job_id "
        "JOIN assets AS asset ON asset.id = job_asset.asset_id "
        "JOIN workflows AS workflow ON workflow.id = asset.workflow_id "
        "LEFT JOIN workers AS worker ON worker.id = job.worker_id "
        "LEFT JOIN workflow_modules AS module ON module.workflow_id = job.workflow_id "
        "AND module.version = workflow.current_version AND module.id = job.module_id "
        "LEFT JOIN module_types AS module_type ON module_type.id = module.type_id "
        "WHERE job_asset.asset_id = :asset_id ORDER BY job.created_at, job.id"
    ), {"asset_id": asset_id}).mappings())
    report_rows = list(connection.execute(text("""
        SELECT job.id AS job_id, job.module_id, COALESCE(module.name, job.module_id) AS module_name,
               job_asset.finished_at, job_asset.report
        FROM job_assets AS job_asset
        JOIN jobs AS job ON job.id = job_asset.job_id
        LEFT JOIN workflow_modules AS module
          ON module.workflow_id = job.workflow_id
         AND module.version = job.version
         AND module.id = job.module_id
        WHERE job_asset.asset_id = :asset_id AND job_asset.report IS NOT NULL
        ORDER BY job_asset.finished_at DESC NULLS LAST, job.id DESC
    """), {"asset_id": asset_id}).mappings())
    messages = list(connection.execute(text(
        "SELECT ts, kind, text, module_id FROM asset_history "
        "WHERE asset_id = :asset_id ORDER BY ts DESC, id DESC"
    ), {"asset_id": asset_id}).mappings())
    log_rows = list(connection.execute(text(
        "SELECT log.ts, log.level, log.text, job.module_id "
        "FROM log_lines AS log "
        "JOIN job_assets AS job_asset ON job_asset.job_id = log.job_id "
        "LEFT JOIN jobs AS job ON job.id = log.job_id "
        "WHERE job_asset.asset_id = :asset_id ORDER BY log.ts, log.id"
    ), {"asset_id": asset_id}).mappings())

    timeline = []
    for row in timeline_rows:
        module_id = row["module_id"]
        started_at = row["started_at"]
        duration = _duration_seconds(row["status"], started_at, row["finished_at"], current_time)
        output_label = _output_label(row["outputs"], row["output_id"])
        timeline.append({
            "module_id": module_id,
            "module_name": row["module_name"],
            "job_id": row["job_id"],
            "status": row["status"],
            "attempts": row["attempt"],
            "worker": row["worker"] or "–",
            "started_at": started_at or row["created_at"],
            "duration_s": duration,
            "output_label": output_label,
        })

    detail["timeline"] = timeline
    detail["reports"] = [
        {key: row[key] for key in ("job_id", "module_id", "module_name", "finished_at", "report")}
        for row in report_rows
    ]
    detail["messages"] = [
        {"ts": row["ts"], "kind": row["kind"], "text": row["text"]}
        for row in messages
    ]
    detail["log"] = [
        {key: row[key] for key in ("ts", "level", "text")}
        for row in log_rows
    ]
    return detail
