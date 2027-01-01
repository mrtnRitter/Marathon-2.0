"""Transactional cleanup writes for expired workflow assets."""

# IMPORTS
from datetime import datetime

from sqlalchemy import Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.engine import Connection


# FUNC
_DEADLINE_SQL = """
CASE workflow.asset_retention_mode
    WHEN 'default' THEN
        (asset.retention_finished_at AT TIME ZONE 'UTC' + INTERVAL '3 months') AT TIME ZONE 'UTC'
    WHEN 'days' THEN
        asset.retention_finished_at + workflow.asset_retention_days * INTERVAL '24 hours'
END
"""
_ACTIVE_JOB_SQL = """
NOT EXISTS (
    SELECT 1
    FROM job_assets AS job_asset
    JOIN jobs AS job ON job.id = job_asset.job_id
    WHERE job_asset.asset_id = asset.id
      AND job.status IN ('open', 'assigned', 'running', 'cancelling')
)
"""
_ACTIVE_CHILD_SQL = """
NOT EXISTS (
    SELECT 1
    FROM assets AS child
    WHERE child.parent_asset_id = asset.id
      AND child.status NOT IN ('done', 'failed', 'cancelled')
)
"""


def cleanup_expired_assets(connection: Connection, now: datetime, *, limit: int = 100) -> int:
    """Delete one bounded block of expired assets without committing the caller's transaction."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 through 100")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    eligible_workflows = connection.execute(
        text(
            "SELECT workflow.id FROM workflows AS workflow "
            "WHERE workflow.deleted_at IS NULL AND workflow.asset_retention_mode <> 'unlimited' "
            "AND EXISTS ("
            "SELECT 1 FROM assets AS asset WHERE asset.workflow_id = workflow.id "
            "AND asset.status IN ('done', 'failed', 'cancelled') "
            "AND asset.retention_finished_at IS NOT NULL "
            f"AND {_DEADLINE_SQL} <= :now "
            f"AND {_ACTIVE_JOB_SQL} AND {_ACTIVE_CHILD_SQL}"
            ") ORDER BY workflow.id LIMIT :limit FOR NO KEY UPDATE OF workflow SKIP LOCKED"
        ),
        {"now": now, "limit": limit},
    ).scalars().all()
    if not eligible_workflows:
        return 0

    workflow_ids = bindparam("workflow_ids", type_=ARRAY(Text()))
    candidate_ids = connection.execute(
        text(
            "SELECT asset.id FROM assets AS asset "
            "JOIN workflows AS workflow ON workflow.id = asset.workflow_id "
            "WHERE workflow.id = ANY(:workflow_ids) AND workflow.deleted_at IS NULL "
            "AND workflow.asset_retention_mode <> 'unlimited' "
            "AND asset.status IN ('done', 'failed', 'cancelled') "
            "AND asset.retention_finished_at IS NOT NULL "
            f"AND {_DEADLINE_SQL} <= :now "
            f"AND {_ACTIVE_JOB_SQL} AND {_ACTIVE_CHILD_SQL} "
            "ORDER BY asset.workflow_id, asset.id LIMIT :limit "
            "FOR UPDATE OF asset SKIP LOCKED"
        ).bindparams(workflow_ids),
        {"workflow_ids": eligible_workflows, "now": now, "limit": limit},
    ).scalars().all()
    if not candidate_ids:
        return 0

    asset_ids = bindparam("asset_ids", type_=ARRAY(Text()))
    deletable_ids = connection.execute(
        text(
            "SELECT asset.id FROM assets AS asset "
            "JOIN workflows AS workflow ON workflow.id = asset.workflow_id "
            "WHERE asset.id = ANY(:asset_ids) AND workflow.deleted_at IS NULL "
            "AND workflow.asset_retention_mode <> 'unlimited' "
            "AND asset.status IN ('done', 'failed', 'cancelled') "
            "AND asset.retention_finished_at IS NOT NULL "
            f"AND {_DEADLINE_SQL} <= :now "
            f"AND {_ACTIVE_JOB_SQL} AND {_ACTIVE_CHILD_SQL} "
            "ORDER BY asset.workflow_id, asset.id"
        ).bindparams(asset_ids),
        {"asset_ids": candidate_ids, "now": now},
    ).scalars().all()
    if not deletable_ids:
        return 0

    connection.execute(
        text("UPDATE watch_files SET retention_purged = true WHERE asset_id = ANY(:asset_ids)").bindparams(asset_ids),
        {"asset_ids": deletable_ids},
    )
    deleted_ids = connection.execute(
        text("DELETE FROM assets WHERE id = ANY(:asset_ids) RETURNING id").bindparams(asset_ids),
        {"asset_ids": deletable_ids},
    ).scalars().all()
    return len(deleted_ids)

