"""Tests for bounded cleanup of expired workflow assets."""

# IMPORTS
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from marathon.modules import load_catalog
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.watch_writes import apply_scan_page, claim_due_modules

from marathon.server.db.asset_retention_writes import cleanup_expired_assets


# CONFIG
NOW = datetime(2025, 12, 30, 12, 0, tzinfo=timezone.utc)


# FUNC
def _workflow(
    connection: Connection,
    workflow_id: str,
    *,
    mode: str = "default",
    days: int | None = None,
    deleted: bool = False,
) -> None:
    connection.execute(
        text(
            "INSERT INTO workflows (id, name, asset_retention_mode, asset_retention_days, deleted_at) "
            "VALUES (:id, :id, :mode, :days, :deleted_at)"
        ),
        {
            "id": workflow_id,
            "mode": mode,
            "days": days,
            "deleted_at": NOW if deleted else None,
        },
    )


def _asset(
    connection: Connection,
    asset_id: str,
    workflow_id: str,
    *,
    finished_at: datetime | None,
    status: str = "done",
    parent_asset_id: str | None = None,
) -> None:
    connection.execute(
        text(
            "INSERT INTO assets (id, workflow_id, name, status, parent_asset_id) "
            "VALUES (:id, :workflow_id, :id, :status, :parent_asset_id)"
        ),
        {
            "id": asset_id,
            "workflow_id": workflow_id,
            "status": status,
            "parent_asset_id": parent_asset_id,
        },
    )
    if finished_at is not None:
        connection.execute(
            text("UPDATE assets SET retention_finished_at = :finished_at WHERE id = :id"),
            {"id": asset_id, "finished_at": finished_at},
        )


def _watch_marker(connection: Connection, workflow_id: str, asset_id: str, path: str) -> None:
    connection.execute(
        text(
            "INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) "
            "VALUES (:workflow_id, 'watch', :now) ON CONFLICT DO NOTHING"
        ),
        {"workflow_id": workflow_id, "now": NOW},
    )
    connection.execute(
        text(
            "INSERT INTO watch_files (workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id) "
            "VALUES (:workflow_id, 'watch', :path, 10, 1, :now, :asset_id)"
        ),
        {"workflow_id": workflow_id, "path": path, "now": NOW, "asset_id": asset_id},
    )


def _scan_source(connection: Connection, workflow_id: str, asset_id: str, path: str) -> None:
    spec = next(item for item in load_catalog() if item["id"] == "watchfolder")
    sync_module_types(connection, [spec])
    settings = {"path": {"location": "local", "worker_id": "server-worker", "path": "/mnt/in"}, "wait_s": 5}
    connection.execute(
        text("INSERT INTO workflows (id, name, active, current_version) VALUES (:id, :id, true, 1)"),
        {"id": workflow_id},
    )
    connection.execute(
        text("INSERT INTO workflow_versions (workflow_id, version) VALUES (:id, 1)"),
        {"id": workflow_id},
    )
    connection.execute(
        text(
            "INSERT INTO workflow_modules "
            "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
            "VALUES (:workflow_id, 1, 'watch-1', 'watchfolder', 'Ingest', 0, 0, :settings)"
        ).bindparams(bindparam("settings", type_=JSONB())),
        {"workflow_id": workflow_id, "settings": settings},
    )
    connection.execute(
        text("INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) VALUES (:id, 'watch-1', :now)"),
        {"id": workflow_id, "now": NOW},
    )
    _asset(connection, asset_id, workflow_id, finished_at=NOW - timedelta(days=200))
    connection.execute(
        text(
            "INSERT INTO watch_files "
            "(workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id) "
            "VALUES (:workflow_id, 'watch-1', :path, 10, 100, :stable_since, :asset_id)"
        ),
        {
            "workflow_id": workflow_id,
            "path": path,
            "stable_since": NOW - timedelta(days=1),
            "asset_id": asset_id,
        },
    )


def _scan_workflow_lock(connection: Connection, workflow_id: str, *, nowait: bool = False):
    suffix = " NOWAIT" if nowait else ""
    return connection.execute(
        text(
            "SELECT workflow.active, module.type_id, module.settings "
            "FROM workflows AS workflow "
            "JOIN workflow_modules AS module "
            "ON module.workflow_id = workflow.id AND module.version = workflow.current_version "
            "WHERE workflow.id = :workflow_id AND workflow.deleted_at IS NULL "
            f"AND module.id = 'watch-1' FOR SHARE OF workflow{suffix}"
        ),
        {"workflow_id": workflow_id},
    ).one()


def _active_job(connection: Connection, workflow_id: str, asset_id: str, status: str) -> None:
    job_id = f"job-{asset_id}"
    connection.execute(
        text("INSERT INTO jobs (id, workflow_id, module_id, status) VALUES (:id, :workflow_id, 'module', :status)"),
        {"id": job_id, "workflow_id": workflow_id, "status": status},
    )
    connection.execute(
        text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
        {"job_id": job_id, "asset_id": asset_id},
    )


# MAIN
def test_cleanup_respects_deadlines_workflow_modes_and_preserves_linked_records(db_engine: Engine) -> None:
    """Delete only expired eligible assets and preserve protected jobs and source markers."""
    boundary = NOW - timedelta(days=92)
    with db_engine.begin() as connection:
        _workflow(connection, "default-wf")
        _workflow(connection, "days-wf", mode="days", days=2)
        _workflow(connection, "unlimited-wf", mode="unlimited")
        _workflow(connection, "deleted-wf", deleted=True)
        _workflow(connection, "jobs-wf")
        _workflow(connection, "child-wf")

        _asset(connection, "default-expired", "default-wf", finished_at=boundary)
        connection.execute(
            text("INSERT INTO jobs (id, workflow_id, module_id, status) VALUES ('job-completed', 'default-wf', 'module', 'succeeded')")
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES ('job-completed', 'default-expired')")
        )
        _asset(connection, "days-expired", "days-wf", finished_at=NOW - timedelta(days=2))
        _asset(
            connection,
            "days-future",
            "days-wf",
            finished_at=NOW - timedelta(days=2) + timedelta(microseconds=1),
        )
        _asset(connection, "unlimited-old", "unlimited-wf", finished_at=NOW - timedelta(days=500))
        _asset(connection, "deleted-old", "deleted-wf", finished_at=NOW - timedelta(days=500))
        _asset(connection, "legacy-null", "default-wf", finished_at=None)
        _asset(connection, "watch-source", "default-wf", finished_at=boundary)
        _asset(connection, "watch-untouched", "default-wf", finished_at=NOW)
        _watch_marker(connection, "default-wf", "watch-source", "/source.mov")
        _watch_marker(connection, "default-wf", "watch-untouched", "/untouched.mov")

        for status in ("open", "assigned", "running", "cancelling"):
            asset_id = f"job-protected-{status}"
            _asset(connection, asset_id, "jobs-wf", finished_at=boundary)
            _active_job(connection, "jobs-wf", asset_id, status)

        _asset(connection, "parent-protected", "child-wf", finished_at=boundary)
        _asset(
            connection,
            "active-child",
            "child-wf",
            finished_at=None,
            status="pending",
            parent_asset_id="parent-protected",
        )

        deleted_count = cleanup_expired_assets(connection, NOW)
        assert connection.in_transaction()
        remaining_ids = set(
            connection.execute(text("SELECT id FROM assets")).scalars().all()
        )
        marked_sources = connection.execute(
            text("SELECT path, asset_id, retention_purged FROM watch_files ORDER BY path")
        ).all()
        job_rows = connection.execute(
            text("SELECT id, status FROM jobs ORDER BY id")
        ).all()

    assert deleted_count == 3
    assert {"default-expired", "days-expired", "watch-source"}.isdisjoint(remaining_ids)
    assert {
        "days-future", "unlimited-old", "deleted-old", "legacy-null", "watch-untouched",
        "parent-protected", "active-child", "job-protected-open", "job-protected-assigned",
        "job-protected-running", "job-protected-cancelling",
    }.issubset(remaining_ids)
    assert marked_sources == [
        ("/source.mov", None, True),
        ("/untouched.mov", "watch-untouched", False),
    ]
    assert len(job_rows) == 5
    assert {row.status for row in job_rows} == {"open", "assigned", "running", "cancelling", "succeeded"}


def test_cleanup_uses_utc_calendar_month_deadline_and_excludes_legacy_null_completion(db_engine: Engine) -> None:
    """Use the clipped UTC calendar-month deadline rather than a fixed day count."""
    finished_at = datetime(2024, 11, 30, 9, 15, tzinfo=timezone.utc)
    exact_deadline = datetime(2025, 2, 28, 9, 15, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        connection.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))
        _workflow(connection, "calendar-wf")
        _asset(connection, "calendar-exact", "calendar-wf", finished_at=finished_at)
        just_after_finish = finished_at + timedelta(microseconds=1)
        _asset(connection, "calendar-not-yet-expired", "calendar-wf", finished_at=just_after_finish)
        _asset(connection, "legacy-null", "calendar-wf", finished_at=None)
        deleted_count = cleanup_expired_assets(
            connection,
            exact_deadline.astimezone(timezone(timedelta(hours=5, minutes=30))),
        )
        remaining = set(connection.execute(text("SELECT id FROM assets")).scalars().all())

    assert deleted_count == 1
    assert "calendar-exact" not in remaining
    assert "calendar-not-yet-expired" in remaining
    assert "legacy-null" in remaining


@pytest.mark.parametrize("limit", [True, False, 0, 101, 1.5, "2"])
def test_cleanup_rejects_invalid_limits(db_engine: Engine, limit: object) -> None:
    """Reject limits outside the integer range 1 through 100, including booleans."""
    with db_engine.begin() as connection:
        with pytest.raises(ValueError):
            cleanup_expired_assets(connection, NOW, limit=limit)  # type: ignore[arg-type]


def test_cleanup_rejects_naive_now(db_engine: Engine) -> None:
    """Require an absolute instant for deadline comparison."""
    with db_engine.begin() as connection:
        with pytest.raises(ValueError):
            cleanup_expired_assets(connection, NOW.replace(tzinfo=None))


def test_cleanup_deletes_at_most_one_hundred_stable_candidates(db_engine: Engine) -> None:
    """Remove only one ordered block even when more assets are eligible."""
    with db_engine.begin() as connection:
        _workflow(connection, "batch-wf")
        for index in range(105):
            _asset(
                connection,
                f"batch-{index:03d}",
                "batch-wf",
                finished_at=NOW - timedelta(days=200),
            )
        deleted_count = cleanup_expired_assets(connection, NOW, limit=100)
        remaining = connection.execute(
            text("SELECT id FROM assets WHERE id LIKE 'batch-%' ORDER BY id")
        ).scalars().all()

    assert deleted_count == 100
    assert remaining == [f"batch-{index:03d}" for index in range(100, 105)]


def test_cleanup_uses_elapsed_utc_hours_for_day_retention(db_engine: Engine) -> None:
    """Add day retention as 24-hour periods even across a database DST transition."""
    finished_at = datetime(2025, 3, 8, 12, 0, tzinfo=timezone.utc)
    exact_deadline = finished_at + timedelta(hours=24)
    with db_engine.begin() as connection:
        connection.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))
        _workflow(connection, "dst-wf", mode="days", days=1)
        _asset(connection, "dst-exact", "dst-wf", finished_at=finished_at)
        deleted_count = cleanup_expired_assets(connection, exact_deadline)

    assert deleted_count == 1


def test_cleanup_skips_assets_locked_by_another_transaction(db_engine: Engine) -> None:
    """Skip a locked candidate rather than waiting or deleting around its lock."""
    with db_engine.begin() as setup_connection:
        _workflow(setup_connection, "locked-wf")
        _asset(setup_connection, "locked-asset", "locked-wf", finished_at=NOW - timedelta(days=200))

    with db_engine.connect() as blocker:
        blocker_transaction = blocker.begin()
        blocker.execute(text("SELECT id FROM assets WHERE id = 'locked-asset' FOR UPDATE"))
        with db_engine.begin() as cleanup_connection:
            deleted_count = cleanup_expired_assets(cleanup_connection, NOW)
            remains = cleanup_connection.execute(
                text("SELECT id FROM assets WHERE id = 'locked-asset'")
            ).scalar_one_or_none()
        blocker_transaction.rollback()

    assert deleted_count == 0
    assert remains == "locked-asset"


def test_cleanup_skips_workflow_held_by_scan_share_lock(db_engine: Engine) -> None:
    """Leave a scan-locked workflow untouched and clean it after the scan releases its lock."""
    workflow_id = "scan-lock-wf"
    asset_id = "scan-lock-asset"
    path = "/mnt/in/scan-lock.mov"
    with db_engine.begin() as setup_connection:
        _scan_source(setup_connection, workflow_id, asset_id, path)

    with db_engine.connect() as scan_connection:
        scan_transaction = scan_connection.begin()
        _scan_workflow_lock(scan_connection, workflow_id)
        with db_engine.begin() as cleanup_connection:
            skipped_count = cleanup_expired_assets(cleanup_connection, NOW)
            preserved_asset = cleanup_connection.execute(
                text("SELECT id FROM assets WHERE id = :id"), {"id": asset_id}
            ).scalar_one_or_none()
            preserved_marker = cleanup_connection.execute(
                text("SELECT asset_id, retention_purged FROM watch_files WHERE workflow_id = :id AND path = :path"),
                {"id": workflow_id, "path": path},
            ).one()
        scan_transaction.commit()

    with db_engine.begin() as cleanup_connection:
        deleted_count = cleanup_expired_assets(cleanup_connection, NOW)
        remaining_asset = cleanup_connection.execute(
            text("SELECT id FROM assets WHERE id = :id"), {"id": asset_id}
        ).scalar_one_or_none()
        marker = cleanup_connection.execute(
            text("SELECT asset_id, retention_purged FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": path},
        ).one()

    assert skipped_count == 0
    assert (preserved_asset, preserved_marker) == (asset_id, (asset_id, False))
    assert (remaining_asset, marker) == (None, (None, True))
    assert deleted_count == 1


def test_scan_waits_for_cleanup_then_keeps_purged_source_without_old_asset_id(db_engine: Engine) -> None:
    """Serialize a scan behind cleanup and retain the purged marker on an unchanged file."""
    workflow_id = "scan-after-cleanup-wf"
    asset_id = "scan-after-cleanup-asset"
    path = "/mnt/in/scan-after-cleanup.mov"
    with db_engine.begin() as setup_connection:
        _scan_source(setup_connection, workflow_id, asset_id, path)

    with db_engine.connect() as cleanup_connection:
        cleanup_transaction = cleanup_connection.begin()
        try:
            deleted_count = cleanup_expired_assets(cleanup_connection, NOW)
            with db_engine.connect() as scan_connection:
                scan_transaction = scan_connection.begin()
                try:
                    with pytest.raises(DBAPIError) as lock_error:
                        _scan_workflow_lock(scan_connection, workflow_id, nowait=True)
                    assert getattr(lock_error.value.orig, "sqlstate", None) == "55P03"
                finally:
                    scan_transaction.rollback()
            cleanup_transaction.commit()
        finally:
            if cleanup_transaction.is_active:
                cleanup_transaction.rollback()

    assert deleted_count == 1
    with db_engine.begin() as scan_connection:
        claims = claim_due_modules(scan_connection, NOW)
        assert len(claims) == 1
        assert apply_scan_page(scan_connection, claims[0], 9201, {path: FileStat(10, 100)}, NOW) == 0
        marker = scan_connection.execute(
            text("SELECT asset_id, retention_purged FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": path},
        ).one()
        asset_count = scan_connection.execute(
            text("SELECT count(*) FROM assets WHERE id = :asset_id"), {"asset_id": asset_id}
        ).scalar_one()

    assert marker == (None, True)
    assert asset_count == 0
