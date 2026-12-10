"""Integration test for scheduled watchfolder pause transitions."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.db.worker_scan_requests import (
    accept_scan_page,
    record_scan_error,
    take_scan_requests,
)
from marathon.server.engine.watch_scan import run_watch_scans
from marathon.server.scheduler import run_schedule_tick


# TEST HELPERS
def _add_worker(connection):
    statement = text(
        "INSERT INTO workers "
        "(id, name, status, skills, capabilities, online, approved, client_available, client_version) "
        "VALUES ('server-worker', 'Server', 'ready', :skills, :capabilities, true, true, true, '') "
        "ON CONFLICT (id) DO UPDATE SET status = 'ready', online = true, approved = true, "
        "client_available = true, skills = :skills, capabilities = :capabilities"
    ).bindparams(bindparam("skills", type_=JSONB), bindparam("capabilities", type_=JSONB))
    connection.execute(statement, {"skills": ["watchfolder"], "capabilities": ["watchfolder"]})


def _complete_watch_scan(db_engine, workflow_id, now, *, files=None, error=None):
    worker_id = "server-worker"
    with db_engine.begin() as connection:
        requested = run_watch_scans(connection, now)
    with db_engine.begin() as connection:
        requests = take_scan_requests(connection, worker_id, now)
        request = connection.execute(
            text("SELECT id FROM worker_scan_requests WHERE workflow_id = :id"),
            {"id": workflow_id},
        ).mappings().one()
        assert request["id"] in {item["id"] for item in requests}
        if error is None:
            result = accept_scan_page(connection, request["id"], worker_id, 0, files or [], True, now)
        else:
            result = record_scan_error(connection, request["id"], worker_id, error, now)
        assert result == "ok"
    with db_engine.begin() as connection:
        applied = run_watch_scans(connection, now)
    return requested, applied


# TESTS
def test_failed_watch_scan_completes_scheduled_run_and_returns_to_waiting(db_engine, tmp_path):
    now = datetime.now(timezone.utc)
    settings = {
        "path": {"location": "local", "worker_id": "server-worker", "path": str(tmp_path / "missing-folder")},
        "include": "",
        "exclude": "",
        "wait_s": 5,
        "recursive": False,
    }
    module = {
        "id": "watch-1",
        "type_id": "watchfolder",
        "name": "Watchfolder",
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": settings,
        "locked": False,
    }

    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Schedule pause {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, [module], [])
        _add_worker(connection)
        connection.execute(
            text(
                "UPDATE workflows SET active = true, schedule_every = 1, schedule_unit = 'hours', "
                "schedule_start = :schedule_start, next_run_at = :next_run_at, schedule_waiting = true "
                "WHERE id = :id"
            ),
            {
                "id": workflow_id,
                "schedule_start": now - timedelta(hours=2),
                "next_run_at": now - timedelta(seconds=1),
            },
        )

    with db_engine.begin() as connection:
        started = run_schedule_tick(connection, now)
    assert started == {"started": [workflow_id], "waiting": []}

    requested, applied = _complete_watch_scan(
        db_engine, workflow_id, now, error="Ordner nicht erreichbar"
    )
    assert requested == 1
    assert applied == 1
    with db_engine.connect() as connection:
        watch = connection.execute(
            text("SELECT last_scan_at, last_error FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).mappings().one()
        assert watch["last_scan_at"] is not None
        assert watch["last_error"] == "Ordner nicht erreichbar"

    with db_engine.begin() as connection:
        finished = run_schedule_tick(connection, now + timedelta(seconds=1))
    assert finished == {"started": [], "waiting": [workflow_id]}


def test_scheduled_run_waits_for_stable_watchfolder_asset_and_completion(db_engine, tmp_path):
    from marathon.server.config import EngineConfig
    from marathon.server.engine.tick import run_engine_tick

    base = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
    run_started_at = base + timedelta(seconds=2)
    first_scan_at = base
    stable_scan_at = base + timedelta(seconds=5)
    folder = tmp_path / "incoming"
    folder.mkdir()
    source_file = folder / "clip.mov"
    source_file.write_bytes(b"unfinished")
    settings = {
        "path": {"location": "local", "worker_id": "server-worker", "path": str(folder)},
        "include": "",
        "exclude": "",
        "wait_s": 5,
        "recursive": False,
    }
    module = {
        "id": "watch-stable",
        "type_id": "watchfolder",
        "name": "Watchfolder",
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": settings,
        "locked": False,
    }

    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Stable schedule {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, [module], [])
        _add_worker(connection)
        connection.execute(
            text(
                "UPDATE workflows SET active = true, schedule_every = 1, schedule_unit = 'hours', "
                "schedule_start = :schedule_start, next_run_at = :next_run_at, schedule_waiting = true "
                "WHERE id = :id"
            ),
            {
                "id": workflow_id,
                "schedule_start": run_started_at - timedelta(hours=2),
                "next_run_at": run_started_at - timedelta(seconds=1),
            },
        )

    with db_engine.begin() as connection:
        assert run_watch_scans(connection, base - timedelta(seconds=1)) == 0
    with db_engine.begin() as connection:
        started = run_schedule_tick(connection, run_started_at)
    assert started == {"started": [workflow_id], "waiting": []}

    first = [{"path": str(source_file), "size": 10, "mtime_ns": 1_000_000_000}]
    requested, applied = _complete_watch_scan(db_engine, workflow_id, first_scan_at, files=first)
    assert (requested, applied) == (1, 0)
    with db_engine.connect() as connection:
        watched_file = connection.execute(
            text(
                "SELECT stable_since, asset_id FROM watch_files "
                "WHERE workflow_id = :workflow_id AND module_id = 'watch-stable'"
            ),
            {"workflow_id": workflow_id},
        ).mappings().one()
        assert watched_file["stable_since"] == first_scan_at
        assert watched_file["asset_id"] is None
    with db_engine.begin() as connection:
        before_stable = run_schedule_tick(connection, run_started_at + timedelta(seconds=1))
    assert before_stable == {"started": [], "waiting": []}

    requested, applied = _complete_watch_scan(db_engine, workflow_id, stable_scan_at, files=first)
    assert (requested, applied) == (1, 0)
    with db_engine.connect() as connection:
        asset = connection.execute(
            text("SELECT id, status FROM assets WHERE workflow_id = :workflow_id"),
            {"workflow_id": workflow_id},
        ).mappings().one()
        assert asset["status"] == "pending"
    with db_engine.begin() as connection:
        asset_pending = run_schedule_tick(connection, stable_scan_at + timedelta(seconds=1))
    assert asset_pending == {"started": [], "waiting": []}

    run_engine_tick(db_engine, stable_scan_at + timedelta(seconds=1), EngineConfig())
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT status FROM assets WHERE id = :id"), {"id": asset["id"]}
        ).scalar_one() == "done"
    with db_engine.begin() as connection:
        completed = run_schedule_tick(connection, stable_scan_at + timedelta(seconds=2))
    assert completed == {"started": [], "waiting": [workflow_id]}
