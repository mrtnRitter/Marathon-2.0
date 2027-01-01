"""Database tests for watchfolder scan writes."""

# IMPORTS
from datetime import datetime, timedelta, timezone
import os
import re

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.catalog_writes import sync_module_types
import marathon.server.db.watch_writes as watch_writes
from marathon.server.db.watch_writes import (
    WatchClaim,
    apply_scan,
    claim_due_modules,
    record_watch_error,
    sync_watch_modules,
)


# FUNC
def insert_watch_workflow(connection, workflow_id, *, active=True, module_id="watch-1", module_name="Ingest", settings=None):
    spec = next(item for item in load_catalog() if item["id"] == "watchfolder")
    sync_module_types(connection, [spec])
    connection.execute(
        text("INSERT INTO workflows (id, name, active, current_version) VALUES (:id, :name, :active, 1)"),
        {"id": workflow_id, "name": workflow_id, "active": active},
    )
    connection.execute(
        text("INSERT INTO workflow_versions (workflow_id, version) VALUES (:workflow_id, 1)"),
        {"workflow_id": workflow_id},
    )
    statement = text(
        "INSERT INTO workflow_modules "
        "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
        "VALUES (:workflow_id, 1, :module_id, 'watchfolder', :module_name, 0, 0, :settings)"
    ).bindparams(bindparam("settings", type_=JSONB()))
    connection.execute(
        statement,
        {
            "workflow_id": workflow_id,
            "module_id": module_id,
            "module_name": module_name,
            "settings": settings if settings is not None else {"path": {"location": "local", "worker_id": "server-worker", "path": "/mnt/in"}, "wait_s": 5},
        },
    )


def add_watch_module(db_engine, workflow_id="wf-watch", *, active=True, module_id="watch-1", module_name="Ingest", settings=None):
    with db_engine.begin() as connection:
        insert_watch_workflow(
            connection,
            workflow_id,
            active=active,
            module_id=module_id,
            module_name=module_name,
            settings=settings,
        )


def get_watch_row(connection, workflow_id="wf-watch", module_id="watch-1"):
    return connection.execute(
        text(
            "SELECT next_scan_at, last_scan_at, last_error, last_new_count FROM watch_modules "
            "WHERE workflow_id = :workflow_id AND module_id = :module_id"
        ),
        {"workflow_id": workflow_id, "module_id": module_id},
    ).mappings().one_or_none()


replacement_message = "Quelldatei kann nicht mehr zugeordnet werden"


def make_watch_asset(db_engine, *, status="pending", workflow_id="wf-replaced"):
    path = "/mnt/in/clip.mxf"
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    original = FileStat(10, 100)
    add_watch_module(db_engine, workflow_id)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        first_claim = claim_due_modules(connection, now)[0]
        assert apply_scan(connection, first_claim, {path: original}, now) == []
        stable_at = now + timedelta(seconds=5)
        second_claim = claim_due_modules(connection, stable_at)[0]
        created = apply_scan(connection, second_claim, {path: original}, stable_at)
        assert len(created) == 1
        asset_id = created[0]
        connection.execute(
            text("UPDATE assets SET status = :status, step_status = :step_status WHERE id = :asset_id"),
            {
                "status": status,
                "step_status": "running" if status == "in_progress" else None,
                "asset_id": asset_id,
            },
        )
    return workflow_id, path, asset_id, now, original


def make_watch_job(db_engine, workflow_id, asset_id, *, status, worker_id="watch-worker"):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=5)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workers (id, name, status, capabilities) "
                "VALUES (:id, 'Watch test worker', 'ready', '[]'::jsonb) ON CONFLICT (id) DO NOTHING"
            ),
            {"id": worker_id},
        )
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
                "settings, created_at, started_at, pickup_deadline) "
                "VALUES ('job-replaced', :workflow_id, 'watch-1', :status, :worker_id, 1, 'watchfolder', 1, "
                "'{}'::jsonb, :now, :started_at, :deadline)"
            ),
            {
                "workflow_id": workflow_id,
                "status": status,
                "worker_id": worker_id,
                "now": now,
                "started_at": now if status == "running" else None,
                "deadline": now + timedelta(seconds=30),
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES ('job-replaced', :asset_id)"),
            {"asset_id": asset_id},
        )


def apply_replacement(connection, workflow_id, path, scanned_at):
    claim = claim_due_modules(connection, scanned_at)[0]
    return apply_scan(connection, claim, {path: FileStat(20, 200)}, scanned_at)


# TESTS
def test_sync_watch_modules_tracks_active_modules_and_removes_stale_rows(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        insert_watch_workflow(connection, "wf-active", active=True)
        insert_watch_workflow(connection, "wf-paused", active=False)
        sync_watch_modules(connection, now)
        rows = connection.execute(text("SELECT workflow_id FROM watch_modules ORDER BY workflow_id")).scalars().all()
        assert rows == ["wf-active"]

        connection.execute(
            text(
                "INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) "
                "VALUES ('wf-paused', 'watch-1', :next_scan_at)"
            ),
            {"next_scan_at": now},
        )
        sync_watch_modules(connection, now)
        assert get_watch_row(connection, "wf-paused") is not None

        connection.execute(
            text("DELETE FROM workflow_modules WHERE workflow_id = 'wf-active' AND version = 1 AND id = 'watch-1'")
        )
        sync_watch_modules(connection, now)
        assert get_watch_row(connection, "wf-active") is None
        assert get_watch_row(connection, "wf-paused") is not None


def test_claim_due_modules_updates_schedule_and_skips_not_due(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        claims = claim_due_modules(connection, now)
        assert len(claims) == 1
        claim = claims[0]
        assert isinstance(claim, WatchClaim)
        assert claim.workflow_id == "wf-watch"
        assert claim.module_id == "watch-1"
        assert claim.module_name == "Ingest"
        assert claim.settings == {"path": {"location": "local", "worker_id": "server-worker", "path": "/mnt/in"}, "wait_s": 5}
        assert claim.next_scan_at == now.replace(second=5)
        assert get_watch_row(connection)["next_scan_at"] == claim.next_scan_at
        assert claim_due_modules(connection, now) == []


def test_claim_due_modules_skips_schedule_waiting_workflow(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET schedule_waiting = true WHERE id = 'wf-watch'"))
        sync_watch_modules(connection, now)
        assert get_watch_row(connection)["next_scan_at"] == now
        assert claim_due_modules(connection, now) == []
        assert get_watch_row(connection)["last_scan_at"] is None


def test_two_connections_never_claim_the_same_locked_module(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)

    first = db_engine.connect()
    first_transaction = first.begin()
    try:
        assert len(claim_due_modules(first, now)) == 1
        with db_engine.connect() as second:
            with second.begin():
                assert claim_due_modules(second, now) == []
    finally:
        first_transaction.rollback()
        first.close()


def test_invalid_settings_log_once_and_retry_after_sixty_seconds(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine, settings={"path": ""})
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        assert claim_due_modules(connection, now) == []
        row = get_watch_row(connection)
        assert row["next_scan_at"] == now + timedelta(seconds=60)
        assert row["last_error"] == "Ordner: Ordner fehlt"
        logs = connection.execute(
            text("SELECT level, text FROM log_lines WHERE workflow_id = 'wf-watch' AND module_id = 'watch-1'")
        ).mappings().all()
        assert [(row["level"], row["text"]) for row in logs] == [("error", "Ordner: Ordner fehlt")]

        retry_at = now.replace(minute=1)
        assert claim_due_modules(connection, retry_at) == []
        row = get_watch_row(connection)
        assert row["next_scan_at"] == now.replace(minute=2)
        assert connection.execute(
            text("SELECT COUNT(*) FROM log_lines WHERE workflow_id = 'wf-watch' AND module_id = 'watch-1'")
        ).scalar_one() == 1


def test_apply_waits_for_stability_then_creates_one_asset(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    path = "/mnt/in/clip.mxf"
    stat = FileStat(123, 1_700_000_000_123_000_000)
    expected_mtime = datetime.fromtimestamp(stat.mtime_ns / 1_000_000_000, tz=timezone.utc).isoformat()
    add_watch_module(db_engine)

    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        first_claim = claim_due_modules(connection, now)[0]
        assert apply_scan(connection, first_claim, {path: stat}, now) == []
        assert get_watch_row(connection)["last_scan_at"] == now
        assert get_watch_row(connection)["last_new_count"] == 0

    second_time = now.replace(second=5)
    with db_engine.begin() as connection:
        second_claim = claim_due_modules(connection, second_time)[0]
        asset_ids = apply_scan(connection, second_claim, {path: stat}, second_time)
        assert get_watch_row(connection)["last_scan_at"] == second_time
        assert len(asset_ids) == 1
        assert get_watch_row(connection)["last_new_count"] == 1
        asset_id = asset_ids[0]
        assert re.fullmatch(r"as-[0-9a-f]{12}", asset_id)

    third_time = now.replace(second=10)
    with db_engine.begin() as connection:
        third_claim = claim_due_modules(connection, third_time)[0]
        assert apply_scan(connection, third_claim, {path: stat}, third_time) == []
        assert get_watch_row(connection)["last_scan_at"] == third_time
        assert get_watch_row(connection)["last_new_count"] == 0
        assets = connection.execute(
            text("SELECT id, name, status, current_module_id, step_status, metadata FROM assets WHERE workflow_id = 'wf-watch'")
        ).mappings().all()
        assert len(assets) == 1
        asset = assets[0]
        assert asset["id"] == asset_id
        assert asset["name"] == os.path.basename(path)
        assert asset["status"] == "pending"
        assert asset["current_module_id"] == "watch-1"
        assert asset["step_status"] is None
        assert asset["metadata"] == {"source_path": path, "size": "123", "mtime": expected_mtime}
        history = connection.execute(
            text("SELECT kind, text FROM asset_history WHERE asset_id = :asset_id"), {"asset_id": asset_id}
        ).mappings().all()
        assert [(row["kind"], row["text"]) for row in history] == [
            ("info", f"Vom Watchfolder „Ingest“ übernommen: {path}")
        ]
        logs = connection.execute(
            text("SELECT level, text FROM log_lines WHERE workflow_id = 'wf-watch' AND module_id = 'watch-1' ORDER BY id")
        ).mappings().all()
        assert [(row["level"], row["text"]) for row in logs] == [("info", "Neue Datei: clip.mxf")]


def test_apply_ignores_superseded_claim_without_writes(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        claim = claim_due_modules(connection, now)[0]
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE watch_modules SET next_scan_at = :next_scan_at WHERE workflow_id = 'wf-watch' AND module_id = 'watch-1'"),
            {"next_scan_at": now.replace(minute=1)},
        )
        assert apply_scan(connection, claim, {"/mnt/in/new.mxf": FileStat(1, 1)}, now) is None
        assert get_watch_row(connection)["last_scan_at"] is None
        assert connection.execute(text("SELECT COUNT(*) FROM assets")).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM watch_files")).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM log_lines")).scalar_one() == 0


def test_apply_keeps_claimed_scan_after_workflow_enters_waiting(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    path = "/mnt/in/new.mxf"
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        claim = claim_due_modules(connection, now)[0]
        connection.execute(text("UPDATE workflows SET schedule_waiting = true WHERE id = 'wf-watch'"))
        assert apply_scan(connection, claim, {path: FileStat(1, 1)}, now) == []
        assert get_watch_row(connection)["last_scan_at"] == now
        assert connection.execute(
            text("SELECT COUNT(*) FROM watch_files WHERE workflow_id = 'wf-watch' AND path = :path"),
            {"path": path},
        ).scalar_one() == 1


@pytest.mark.parametrize("change", ["pause", "settings", "removed"])
def test_apply_ignores_paused_or_reconfigured_workflow(db_engine, change):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        claim = claim_due_modules(connection, now)[0]
    with db_engine.begin() as connection:
        if change == "pause":
            connection.execute(text("UPDATE workflows SET active = false WHERE id = 'wf-watch'"))
        elif change == "removed":
            connection.execute(text("DELETE FROM workflow_modules WHERE workflow_id = 'wf-watch' AND version = 1 AND id = 'watch-1'"))
        else:
            statement = text(
                "UPDATE workflow_modules SET settings = :settings "
                "WHERE workflow_id = 'wf-watch' AND version = 1 AND id = 'watch-1'"
            ).bindparams(bindparam("settings", type_=JSONB()))
            connection.execute(statement, {"settings": {"path": {"location": "local", "worker_id": "server-worker", "path": "/mnt/other"}, "wait_s": 5}})
        assert apply_scan(connection, claim, {"/mnt/in/new.mxf": FileStat(1, 1)}, now) is None
        assert get_watch_row(connection)["last_scan_at"] is None
        assert connection.execute(text("SELECT COUNT(*) FROM assets")).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM watch_files")).scalar_one() == 0



def test_scan_pages_match_whole_scan_and_ignore_duplicate_paths(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    paged_workflow = "wf-paged"
    whole_workflow = "wf-whole"
    first_path = "/mnt/in/first.mxf"
    second_path = "/mnt/in/second.mxf"
    listing = {
        first_path: FileStat(10, 100),
        second_path: FileStat(20, 200),
    }
    add_watch_module(db_engine, paged_workflow)
    add_watch_module(db_engine, whole_workflow)

    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        first_claims = {claim.workflow_id: claim for claim in claim_due_modules(connection, now)}
        for workflow_id in (paged_workflow, whole_workflow):
            assert apply_scan(connection, first_claims[workflow_id], listing, now) == []

        second_time = now + timedelta(seconds=5)
        second_claims = {claim.workflow_id: claim for claim in claim_due_modules(connection, second_time)}
        assert len(apply_scan(connection, second_claims[whole_workflow], listing, second_time)) == 2
        paged_claim = second_claims[paged_workflow]
        assert watch_writes.apply_scan_page(
            connection, paged_claim, 9001, {first_path: listing[first_path]}, second_time
        ) == 1
        assert connection.execute(
            text("SELECT run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": paged_workflow},
        ).scalar_one() == 1
        assert watch_writes.apply_scan_page(
            connection,
            paged_claim,
            9001,
            {second_path: listing[second_path], first_path: FileStat(999, 999)},
            second_time,
        ) == 1
        assert connection.execute(
            text("SELECT run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": paged_workflow},
        ).scalar_one() == 2
        assert watch_writes.finish_scan(connection, paged_claim, 9001, second_time) is None

        paged_rows = connection.execute(
            text("SELECT path, size, mtime_ns, missing_since FROM watch_files WHERE workflow_id = :id ORDER BY path"),
            {"id": paged_workflow},
        ).mappings().all()
        whole_rows = connection.execute(
            text("SELECT path, size, mtime_ns, missing_since FROM watch_files WHERE workflow_id = :id ORDER BY path"),
            {"id": whole_workflow},
        ).mappings().all()
        assert [dict(row) for row in paged_rows] == [dict(row) for row in whole_rows]
        assert [row["path"] for row in paged_rows] == [first_path, second_path]
        assert connection.execute(
            text("SELECT last_new_count, run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": paged_workflow},
        ).one() == (2, 0)
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :id"), {"id": paged_workflow}
        ).scalar_one() == 2


def test_finish_scan_marks_only_unseen_assets_missing(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    workflow_id = "wf-finish-pages"
    first_path = "/mnt/in/first.mxf"
    second_path = "/mnt/in/second.mxf"
    listing = {first_path: FileStat(10, 100), second_path: FileStat(20, 200)}
    add_watch_module(db_engine, workflow_id)

    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        first_claim = claim_due_modules(connection, now)[0]
        assert apply_scan(connection, first_claim, listing, now) == []
        second_time = now + timedelta(seconds=5)
        second_claim = claim_due_modules(connection, second_time)[0]
        assert len(apply_scan(connection, second_claim, listing, second_time)) == 2
        finish_time = now + timedelta(seconds=10)
        finish_claim = claim_due_modules(connection, finish_time)[0]
        assert record_watch_error(connection, workflow_id, "watch-1", "Vorübergehend nicht erreichbar") is True
        assert watch_writes.apply_scan_page(
            connection, finish_claim, 9002, {first_path: listing[first_path]}, finish_time
        ) == 0
        assert watch_writes.finish_scan(connection, finish_claim, 9002, finish_time) == (
            "Ordner wieder erreichbar: /mnt/in"
        )

        rows = connection.execute(
            text("SELECT path, missing_since FROM watch_files WHERE workflow_id = :id ORDER BY path"),
            {"id": workflow_id},
        ).mappings().all()
        assert [(row["path"], row["missing_since"]) for row in rows] == [
            (first_path, None),
            (second_path, finish_time),
        ]
        assert connection.execute(
            text("SELECT last_scan_at, last_new_count, run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).one() == (finish_time, 0, 0)


def test_aborted_scan_keeps_unseen_files_and_publishes_run_count(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    workflow_id = "wf-aborted-pages"
    first_path = "/mnt/in/first.mxf"
    second_path = "/mnt/in/second.mxf"
    new_path = "/mnt/in/new.mxf"
    listing = {first_path: FileStat(10, 100), second_path: FileStat(20, 200)}
    add_watch_module(db_engine, workflow_id)

    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        first_claim = claim_due_modules(connection, now)[0]
        assert apply_scan(connection, first_claim, listing, now) == []
        second_time = now + timedelta(seconds=5)
        second_claim = claim_due_modules(connection, second_time)[0]
        assert len(apply_scan(connection, second_claim, listing, second_time)) == 2

        third_time = now + timedelta(seconds=10)
        third_claim = claim_due_modules(connection, third_time)[0]
        assert watch_writes.apply_scan_page(
            connection, third_claim, 9003, {new_path: FileStat(30, 300)}, third_time
        ) == 0
        watch_writes.close_aborted_scan(connection, workflow_id, "watch-1")
        assert connection.execute(
            text("SELECT last_new_count, run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).one() == (0, 0)
        assert connection.execute(
            text("SELECT missing_since FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": second_path},
        ).scalar_one() is None

        fourth_time = now + timedelta(seconds=15)
        fourth_claim = claim_due_modules(connection, fourth_time)[0]
        assert watch_writes.apply_scan_page(
            connection, fourth_claim, 9004, {new_path: FileStat(30, 300)}, fourth_time
        ) == 1
        assert connection.execute(
            text("SELECT run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).scalar_one() == 1
        watch_writes.close_aborted_scan(connection, workflow_id, "watch-1")
        assert connection.execute(
            text("SELECT last_new_count, run_new_count, last_scan_at FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).one() == (1, 0, second_time)
        assert connection.execute(
            text("SELECT missing_since FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": second_path},
        ).scalar_one() is None

def test_purged_source_stays_retained_until_file_changes(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    workflow_id = "wf-purged-source"
    path = "/mnt/in/retained.mxf"
    original = FileStat(10, 100)
    changed = FileStat(11, 101)
    add_watch_module(db_engine, workflow_id)

    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        connection.execute(
            text(
                "INSERT INTO watch_files "
                "(workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id, missing_since, retention_purged) "
                "VALUES (:workflow_id, 'watch-1', :path, :size, :mtime_ns, :stable_since, NULL, NULL, true)"
            ),
            {
                "workflow_id": workflow_id,
                "path": path,
                "size": original.size,
                "mtime_ns": original.mtime_ns,
                "stable_since": now - timedelta(days=1),
            },
        )
        claim = claim_due_modules(connection, now)[0]
        assert watch_writes.apply_scan_page(connection, claim, 9101, {path: original}, now) == 0
        assert watch_writes.apply_scan_page(connection, claim, 9101, {path: original}, now) == 0
        assert watch_writes.finish_scan(connection, claim, 9101, now) is None
        row = connection.execute(
            text(
                "SELECT size, mtime_ns, asset_id, missing_since, retention_purged "
                "FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"
            ),
            {"workflow_id": workflow_id, "path": path},
        ).mappings().one()
        assert (row["size"], row["mtime_ns"], row["asset_id"], row["missing_since"], row["retention_purged"]) == (
            original.size, original.mtime_ns, None, None, True
        )
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :workflow_id"), {"workflow_id": workflow_id}
        ).scalar_one() == 0

        repeated_at = now + timedelta(seconds=5)
        repeated_claim = claim_due_modules(connection, repeated_at)[0]
        assert watch_writes.apply_scan_page(
            connection, repeated_claim, 9102, {path: original}, repeated_at
        ) == 0
        assert watch_writes.finish_scan(connection, repeated_claim, 9102, repeated_at) is None
        assert connection.execute(
            text("SELECT asset_id, retention_purged FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"),
            {"workflow_id": workflow_id, "path": path},
        ).one() == (None, True)
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :workflow_id"), {"workflow_id": workflow_id}
        ).scalar_one() == 0

        missing_at = now + timedelta(seconds=10)
        missing_claim = claim_due_modules(connection, missing_at)[0]
        assert watch_writes.finish_scan(connection, missing_claim, 9103, missing_at) is None
        missing_since = connection.execute(
            text("SELECT missing_since FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"),
            {"workflow_id": workflow_id, "path": path},
        ).scalar_one()
        assert missing_since == missing_at
        assert connection.execute(
            text("SELECT retention_purged FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"),
            {"workflow_id": workflow_id, "path": path},
        ).scalar_one() is True

        returned_at = now + timedelta(seconds=15)
        returned_claim = claim_due_modules(connection, returned_at)[0]
        assert watch_writes.apply_scan_page(connection, returned_claim, 9104, {path: original}, returned_at) == 0
        assert connection.execute(
            text("SELECT missing_since, retention_purged FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"),
            {"workflow_id": workflow_id, "path": path},
        ).one() == (None, True)

        changed_at = now + timedelta(seconds=20)
        changed_claim = claim_due_modules(connection, changed_at)[0]
        assert watch_writes.apply_scan_page(connection, changed_claim, 9105, {path: changed}, changed_at) == 0
        assert connection.execute(
            text(
                "SELECT size, mtime_ns, stable_since, asset_id, retention_purged "
                "FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"
            ),
            {"workflow_id": workflow_id, "path": path},
        ).one() == (changed.size, changed.mtime_ns, changed_at, None, False)
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :workflow_id"), {"workflow_id": workflow_id}
        ).scalar_one() == 0

        stable_at = now + timedelta(seconds=25)
        stable_claim = claim_due_modules(connection, stable_at)[0]
        assert watch_writes.apply_scan_page(connection, stable_claim, 9106, {path: changed}, stable_at) == 1
        assert connection.execute(
            text("SELECT asset_id, retention_purged FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"),
            {"workflow_id": workflow_id, "path": path},
        ).one() == (
            connection.execute(
                text("SELECT id FROM assets WHERE workflow_id = :workflow_id"), {"workflow_id": workflow_id}
            ).scalar_one(),
            False,
        )
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :workflow_id"), {"workflow_id": workflow_id}
        ).scalar_one() == 1


def test_watch_error_is_deduplicated_and_cleared_after_success(db_engine):
    now = datetime(2025, 1, 1, tzinfo=timezone.utc)
    add_watch_module(db_engine)
    with db_engine.begin() as connection:
        sync_watch_modules(connection, now)
        claim = claim_due_modules(connection, now)[0]
        assert record_watch_error(connection, "wf-watch", "watch-1", "Netzwerkfehler") is True
        assert get_watch_row(connection)["last_scan_at"] is not None
        assert record_watch_error(connection, "wf-watch", "watch-1", "Netzwerkfehler") is False
        assert connection.execute(
            text("SELECT COUNT(*) FROM log_lines WHERE workflow_id = 'wf-watch' AND module_id = 'watch-1'")
        ).scalar_one() == 1
        assert apply_scan(connection, claim, {}, now) == []
        row = get_watch_row(connection)
        assert row["last_error"] is None
        logs = connection.execute(
            text("SELECT level, text FROM log_lines WHERE workflow_id = 'wf-watch' AND module_id = 'watch-1' ORDER BY id")
        ).mappings().all()
        assert [(row["level"], row["text"]) for row in logs] == [
            ("warn", "Netzwerkfehler"),
            ("info", "Ordner wieder erreichbar: /mnt/in"),
        ]


@pytest.mark.parametrize(("old_status", "expected_status"), [("pending", "failed"), ("done", "done")])
def test_replaced_file_resets_watch_state_and_reingests_after_stability(db_engine, old_status, expected_status):
    workflow_id, path, old_asset_id, now, _original = make_watch_asset(db_engine, status=old_status)
    analysis_metadata = {
        "video": {"width": 1920, "height": 1080},
        "audio": {"tracks": [{"track_index": 0, "peak_dbfs": -12.5, "audible": True}]},
    }
    with db_engine.begin() as connection:
        metadata = connection.execute(
            text("SELECT metadata FROM assets WHERE id = :id"), {"id": old_asset_id}
        ).scalar_one()
        connection.execute(
            text("UPDATE assets SET metadata = :metadata WHERE id = :id")
            .bindparams(bindparam("metadata", type_=JSONB())),
            {"id": old_asset_id, "metadata": {**metadata, "analysis": analysis_metadata}},
        )
        analysis_payload = connection.execute(
            text("SELECT (metadata -> 'analysis')::text FROM assets WHERE id = :id"),
            {"id": old_asset_id},
        ).scalar_one().encode("utf-8")
    replaced_at = now + timedelta(seconds=10)
    replacement = FileStat(20, 200)

    with db_engine.begin() as connection:
        assert apply_replacement(connection, workflow_id, path, replaced_at) == []
        watch_file = connection.execute(
            text("SELECT size, mtime_ns, stable_since, asset_id FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": path},
        ).mappings().one()
        assert (watch_file["size"], watch_file["mtime_ns"], watch_file["stable_since"], watch_file["asset_id"]) == (
            replacement.size, replacement.mtime_ns, replaced_at, None
        )
        old_asset = connection.execute(
            text("SELECT status FROM assets WHERE id = :id"), {"id": old_asset_id}
        ).scalar_one()
        assert old_asset == expected_status
        historical_analysis = connection.execute(
            text("SELECT (metadata -> 'analysis')::text FROM assets WHERE id = :id"),
            {"id": old_asset_id},
        ).scalar_one().encode("utf-8")
        assert historical_analysis == analysis_payload
        history = connection.execute(
            text("SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id"),
            {"id": old_asset_id},
        ).mappings().all()
        if old_status == "pending":
            assert [(row["kind"], row["text"]) for row in history][-1] == ("error", replacement_message)
        else:
            assert all(row["text"] != replacement_message for row in history)

        stable_at = replaced_at + timedelta(seconds=5)
        new_claim = claim_due_modules(connection, stable_at)[0]
        new_ids = apply_scan(connection, new_claim, {path: replacement}, stable_at)
        assert len(new_ids) == 1
        assert new_ids[0] != old_asset_id
        new_asset = connection.execute(
            text("SELECT status, parent_asset_id FROM assets WHERE id = :id"), {"id": new_ids[0]}
        ).one()
        assert new_asset == ("pending", None)
        assert connection.execute(
            text("SELECT status FROM assets WHERE id = :id"), {"id": old_asset_id}
        ).scalar_one() == expected_status
        new_metadata = connection.execute(
            text("SELECT metadata FROM assets WHERE id = :id"), {"id": new_ids[0]}
        ).scalar_one()
        assert "analysis" not in new_metadata


@pytest.mark.parametrize(("job_status", "expected_job_status"), [("running", "cancelling"), ("assigned", "cancelled")])
def test_replaced_file_cancels_active_job_and_fails_asset(db_engine, job_status, expected_job_status):
    workflow_id, path, old_asset_id, now, _original = make_watch_asset(db_engine, status="in_progress")
    make_watch_job(db_engine, workflow_id, old_asset_id, status=job_status)
    replaced_at = now + timedelta(seconds=10)

    with db_engine.begin() as connection:
        assert apply_replacement(connection, workflow_id, path, replaced_at) == []
        job = connection.execute(
            text("SELECT status, error FROM jobs WHERE id = 'job-replaced'")
        ).one()
        assert job == (expected_job_status, replacement_message)
        assert connection.execute(
            text("SELECT status FROM assets WHERE id = :id"), {"id": old_asset_id}
        ).scalar_one() == "failed"
        assert connection.execute(
            text("SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id DESC LIMIT 1"),
            {"id": old_asset_id},
        ).one() == ("error", replacement_message)
        if job_status == "assigned":
            assert connection.execute(
                text("SELECT step_status FROM assets WHERE id = :id"), {"id": old_asset_id}
            ).scalar_one() is None


def test_unchanged_owned_file_is_not_failed(db_engine):
    workflow_id, path, old_asset_id, now, original = make_watch_asset(db_engine)
    scanned_at = now + timedelta(seconds=10)

    with db_engine.begin() as connection:
        claim = claim_due_modules(connection, scanned_at)[0]
        assert apply_scan(connection, claim, {path: original}, scanned_at) == []
        assert connection.execute(
            text("SELECT asset_id FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": path},
        ).scalar_one() == old_asset_id
        assert connection.execute(
            text("SELECT status FROM assets WHERE id = :id"), {"id": old_asset_id}
        ).scalar_one() == "pending"
        assert connection.execute(
            text("SELECT COUNT(*) FROM asset_history WHERE asset_id = :id AND text = :message"),
            {"id": old_asset_id, "message": replacement_message},
        ).scalar_one() == 0


def test_repeated_replacement_page_does_not_fail_asset_twice(db_engine):
    workflow_id, path, old_asset_id, now, _original = make_watch_asset(db_engine)
    scanned_at = now + timedelta(seconds=10)
    replacement = FileStat(20, 200)

    with db_engine.begin() as connection:
        claim = claim_due_modules(connection, scanned_at)[0]
        scan_no = 8123
        assert watch_writes.apply_scan_page(connection, claim, scan_no, {path: replacement}, scanned_at) == 0
        assert watch_writes.apply_scan_page(connection, claim, scan_no, {path: replacement}, scanned_at) == 0
        assert connection.execute(
            text("SELECT COUNT(*) FROM asset_history WHERE asset_id = :id AND text = :message"),
            {"id": old_asset_id, "message": replacement_message},
        ).scalar_one() == 1
        watch_file = connection.execute(
            text("SELECT asset_id, size, stable_since FROM watch_files WHERE workflow_id = :id AND path = :path"),
            {"id": workflow_id, "path": path},
        ).one()
        assert watch_file == (None, replacement.size, scanned_at)
