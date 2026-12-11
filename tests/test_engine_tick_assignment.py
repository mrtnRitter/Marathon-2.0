"""Tests for the release engine tick and runner."""

# IMPORTS
from datetime import datetime, timedelta, timezone
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.server.config import EngineConfig
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.db.share_checks import request_share_check
from marathon.server.engine.jobs import apply_job_result
from marathon.server.engine.tick import (
    EngineRunner,
    advance_assets,
    assign_jobs,
    expire_pickups,
    fail_lost_workers,
    finish_pausing,
    run_engine_tick,
)


# CONFIG

from engine_helpers import NOW, _connection, _module

# FUNC

def _workflow(
    db_engine,
    modules: list[dict] | None = None,
    connections: list[dict] | None = None,
    *,
    active: bool = True,
    pausing: bool = False,
) -> str:
    modules = modules or [
        _module("watch", "watchfolder", "Watchfolder"),
        _module("copy", "copy_file", "Kopieren"),
        _module("move", "move_file", "Verschieben"),
    ]
    connections = connections if connections is not None else [
        _connection("watch", "success", "copy"),
        _connection("copy", "success", "move"),
    ]
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
        workflow_id = create_workflow(connection, f"Tick test {uuid4().hex[:8]}", "")
        save_graph(connection, workflow_id, 1, modules, connections)
        connection.execute(
            text("UPDATE workflows SET active = :active, pausing = :pausing WHERE id = :id"),
            {"id": workflow_id, "active": active, "pausing": pausing},
        )
    return workflow_id

def _asset(
    db_engine,
    workflow_id: str,
    asset_id: str = "asset-1",
    *,
    status: str = "in_progress",
    current_module_id: str | None = "copy",
    step_status: str | None = "waiting",
    metadata: dict | None = None,
    attempts: int = 0,
    wait_until: datetime | None = None,
    list_position: int = 1,
) -> None:
    metadata = {"path": f"/data/{asset_id}.mov"} if metadata is None else metadata
    statement = text(
        "INSERT INTO assets "
        "(id, workflow_id, name, status, current_module_id, step_status, metadata, attempts, wait_until, list_position) "
        "VALUES (:id, :workflow_id, :name, :status, :current_module_id, :step_status, :metadata, "
        ":attempts, :wait_until, :list_position)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": asset_id,
                "workflow_id": workflow_id,
                "name": f"{asset_id}.mov",
                "status": status,
                "current_module_id": current_module_id,
                "step_status": step_status,
                "metadata": metadata,
                "attempts": attempts,
                "wait_until": wait_until,
                "list_position": list_position,
            },
        )

def _worker(
    db_engine,
    worker_id: str = "worker-1",
    *,
    name: str = "GPU",
    status: str = "ready",
    capabilities: list[str] | None = None,
    skills: list[str] | None = None,
    online: bool = True,
    last_seen: datetime | None = NOW,
    created_at: datetime = NOW,
) -> None:
    capabilities = ["copy_file", "move_file"] if capabilities is None else capabilities
    skills = capabilities if skills is None else skills
    statement = text(
        "INSERT INTO workers "
        "(id, name, status, online, skills, capabilities, last_seen, created_at) "
        "VALUES (:id, :name, :status, :online, :skills, :capabilities, :last_seen, :created_at) "
        "ON CONFLICT (id) DO NOTHING"
    ).bindparams(bindparam("skills", type_=JSONB), bindparam("capabilities", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(
            statement,
            {
                "id": worker_id,
                "name": name,
                "status": status,
                "online": online,
                "skills": skills,
                "capabilities": capabilities,
                "last_seen": last_seen,
                "created_at": created_at,
            },
        )

def _job(
    db_engine,
    workflow_id: str,
    *,
    job_id: str = "job-1",
    asset_id: str = "asset-1",
    module_id: str = "copy",
    worker_id: str = "worker-1",
    status: str = "running",
    created_at: datetime = NOW,
    pickup_deadline: datetime | None = NOW + timedelta(seconds=10),
) -> None:
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
                "settings, pickup_deadline, created_at, started_at) "
                "VALUES (:id, :workflow_id, :module_id, :status, :worker_id, 1, :type_id, 1, '{}'::jsonb, "
                ":pickup_deadline, :created_at, :started_at)"
            ),
            {
                "id": job_id,
                "workflow_id": workflow_id,
                "module_id": module_id,
                "status": status,
                "worker_id": worker_id,
                "type_id": "copy_file" if module_id == "copy" else "move_file",
                "pickup_deadline": pickup_deadline,
                "created_at": created_at,
                "started_at": created_at if status in {"running", "cancelling"} else None,
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
            {"job_id": job_id, "asset_id": asset_id},
        )

def _rows(db_engine, query: str, **params) -> list[dict]:
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(query), params).mappings()]

def _asset_row(db_engine, asset_id: str) -> dict:
    return _rows(db_engine, "SELECT * FROM assets WHERE id = :id", id=asset_id)[0]

def _job_row(db_engine, job_id: str) -> dict:
    return _rows(db_engine, "SELECT * FROM jobs WHERE id = :id", id=job_id)[0]

def _history(db_engine, asset_id: str) -> list[dict]:
    return _rows(
        db_engine,
        "SELECT kind, text FROM asset_history WHERE asset_id = :id ORDER BY id",
        id=asset_id,
    )

def _step(db_engine, function, *args) -> int:
    with db_engine.begin() as connection:
        return function(connection, *args)

def _job_counts(db_engine, workflow_ids: list[str]) -> dict[str, int]:
    return {
        workflow_id: count
        for workflow_id, count in (
            (row["workflow_id"], row["count"])
            for row in _rows(
                db_engine,
                "SELECT workflow_id, count(*) AS count FROM jobs WHERE workflow_id = ANY(:ids) "
                "AND status IN ('assigned', 'running', 'cancelling') GROUP BY workflow_id",
                ids=workflow_ids,
            )
        )
    }

# TESTS

def test_assign_prefers_skill_rank(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "normal", skills=["move_file", "copy_file"])
    _worker(db_engine, "preferred", skills=["copy_file", "move_file"])

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _rows(db_engine, "SELECT worker_id FROM jobs")[0]["worker_id"] == "preferred"

def test_assign_skips_workers_without_matching_skill_or_capability(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "skill-missing", skills=["move_file"])
    _worker(db_engine, "capability-missing", capabilities=["move_file"], skills=["copy_file"])
    _worker(db_engine, "offline", online=False)
    _worker(db_engine, "stopped", status="stopped")

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(db_engine, "SELECT id FROM jobs") == []
    assert _asset_row(db_engine, "asset-1")["step_status"] == "waiting"

def test_worker_with_active_job_gets_no_second_job(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "active", step_status="running")
    _job(db_engine, workflow_id, job_id="active-job", asset_id="active", status="running")
    _asset(db_engine, workflow_id, "waiting", list_position=2)
    _worker(db_engine, "other", name="Other", skills=["move_file"])

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(db_engine, "SELECT id FROM jobs WHERE status = 'assigned'") == []
    assert _asset_row(db_engine, "waiting")["step_status"] == "waiting"

def test_no_jobs_for_stopped_or_offline_workers(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "stopped", status="stopped")
    _worker(db_engine, "offline", status="ready", online=False)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(db_engine, "SELECT id FROM jobs") == []

def test_round_robin_within_tick(db_engine):
    workflow_a = _workflow(db_engine)
    workflow_b = _workflow(db_engine)
    for workflow_id, prefix in ((workflow_a, "a"), (workflow_b, "b")):
        for position in range(3):
            _asset(db_engine, workflow_id, f"{prefix}-{position}", list_position=position)
    _worker(db_engine, "worker-a", name="A")
    _worker(db_engine, "worker-b", name="B")

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 2
    counts = _job_counts(db_engine, [workflow_a, workflow_b])
    assert counts == {workflow_a: 1, workflow_b: 1}

def test_round_robin_across_ticks(db_engine):
    workflow_a = _workflow(db_engine)
    workflow_b = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET last_assigned_at = :at WHERE id = :id"),
            {"at": NOW - timedelta(days=1), "id": workflow_b},
        )
    _asset(db_engine, workflow_a, "a-asset")
    _asset(db_engine, workflow_b, "b-asset")
    _worker(db_engine)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    first = _rows(db_engine, "SELECT workflow_id, id FROM jobs WHERE status = 'assigned'")[0]
    assert first["workflow_id"] == workflow_a
    with db_engine.begin() as connection:
        apply_job_result(connection, first["id"], "worker-1", {"outcome": "success", "output": "success"}, NOW, 3)

    assert _step(db_engine, assign_jobs, NOW + timedelta(seconds=1), EngineConfig()) == 1
    second = _rows(db_engine, "SELECT workflow_id FROM jobs WHERE workflow_id = :id", id=workflow_b)
    assert len(second) == 1

def test_assign_does_not_lock_idle_workers(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "a-idle", capabilities=["move_file"])
    _worker(db_engine, "b-target", capabilities=["copy_file"])

    with db_engine.connect() as blocker:
        blocker.exec_driver_sql("BEGIN")
        blocker.execute(text("SELECT id FROM workers WHERE id = 'a-idle' FOR UPDATE"))
        try:
            started = monotonic()
            with db_engine.begin() as connection:
                connection.execute(text("SET LOCAL lock_timeout = '2s'"))
                assigned = assign_jobs(connection, NOW, EngineConfig())
            elapsed = monotonic() - started
        finally:
            blocker.rollback()

    assert assigned == 1
    assert elapsed < 2
    assert _rows(db_engine, "SELECT worker_id FROM jobs")[0]["worker_id"] == "b-target"

@pytest.mark.parametrize("parallel", ["3", True, 0, 17])
def test_invalid_parallel_setting_uses_single_asset_jobs(db_engine, parallel):
    workflow_id = _workflow(db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflow_modules SET settings = :settings WHERE workflow_id = :id AND id = 'copy'").bindparams(
                bindparam("settings", type_=JSONB)
            ),
            {"id": workflow_id, "settings": {"parallel": parallel}},
        )
    for position in range(5):
        _asset(db_engine, workflow_id, f"asset-{position}", list_position=position)
    _worker(db_engine)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert len(_rows(db_engine, "SELECT id FROM jobs")) == 1
    assert len(_rows(db_engine, "SELECT asset_id FROM job_assets")) == 1

def test_parallel_batches_waiting_assets_in_list_order(db_engine):
    workflow_id = _workflow(
        db_engine,
        [_module("watch", "watchfolder"), _module("copy", "copy_file")],
        [_connection("watch", "success", "copy")],
    )
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflow_modules SET settings = '{\"parallel\": 3}'::jsonb WHERE workflow_id = :id AND id = 'copy'"),
            {"id": workflow_id},
        )
    for position in range(5):
        _asset(db_engine, workflow_id, f"asset-{position}", list_position=position)
    _worker(db_engine)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 3
    jobs = _rows(db_engine, "SELECT id FROM jobs")
    assert len(jobs) == 1
    assigned_assets = _rows(
        db_engine,
        "SELECT ja.asset_id FROM job_assets AS ja JOIN assets AS a ON a.id = ja.asset_id "
        "WHERE ja.job_id = :job_id ORDER BY a.list_position, a.id",
        job_id=jobs[0]["id"],
    )
    assert [row["asset_id"] for row in assigned_assets] == [f"asset-{index}" for index in range(3)]

def test_asset_without_path_is_failed_and_excluded_from_batch(db_engine):
    workflow_id = _workflow(
        db_engine,
        [_module("watch", "watchfolder"), _module("copy", "copy_file")],
        [_connection("watch", "success", "copy")],
    )
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflow_modules SET settings = '{\"parallel\": 2}'::jsonb WHERE workflow_id = :id AND id = 'copy'"),
            {"id": workflow_id},
        )
    _asset(db_engine, workflow_id, "missing", metadata={}, list_position=0)
    _asset(db_engine, workflow_id, "valid-1", list_position=1)
    _asset(db_engine, workflow_id, "valid-2", list_position=2)
    _worker(db_engine)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 3
    assert _asset_row(db_engine, "missing")["status"] == "failed"
    assert _history(db_engine, "missing")[0]["text"] == "Asset hat keine Datei"
    assert {row["asset_id"] for row in _rows(db_engine, "SELECT asset_id FROM job_assets")} == {"valid-1", "valid-2"}

def test_skill_rank_example_and_tick_worker_limit(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "copy-asset", current_module_id="copy", list_position=1)
    _asset(db_engine, workflow_id, "move-asset", current_module_id="move", list_position=2)
    _worker(db_engine, "worker-a", name="A", skills=["copy_file", "move_file"])
    _worker(db_engine, "worker-b", name="B", skills=["move_file", "copy_file"])

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 2
    assigned = {
        row["asset_id"]: row["worker_id"]
        for row in _rows(db_engine, "SELECT ja.asset_id, j.worker_id FROM job_assets AS ja JOIN jobs AS j ON j.id = ja.job_id")
    }
    assert assigned == {"copy-asset": "worker-a", "move-asset": "worker-b"}

def test_busy_best_rank_worker_falls_back_to_next_candidate(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "active", step_status="running")
    _job(db_engine, workflow_id, job_id="active-job", asset_id="active", worker_id="worker-a")
    _asset(db_engine, workflow_id, "waiting", list_position=2)
    _worker(db_engine, "worker-a", name="A", skills=["copy_file", "move_file"])
    _worker(db_engine, "worker-b", name="B", skills=["move_file", "copy_file"])

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _rows(db_engine, "SELECT worker_id FROM jobs WHERE id <> 'active-job'")[0]["worker_id"] == "worker-b"

def test_equal_skill_rank_prefers_worker_name(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "z-worker", name="Zulu", skills=["copy_file"])
    _worker(db_engine, "b-worker", name="Alpha", skills=["copy_file"])
    _worker(db_engine, "a-worker", name="Alpha", skills=["copy_file"])

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _rows(db_engine, "SELECT worker_id FROM jobs")[0]["worker_id"] == "a-worker"

def test_asset_without_path_fails_without_available_worker(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={})

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _asset_row(db_engine, "asset-1")["status"] == "failed"
    assert _history(db_engine, "asset-1")[0]["text"] == "Asset hat keine Datei"
    assert _rows(db_engine, "SELECT id FROM jobs") == []

@pytest.mark.parametrize(("approved", "client_available"), [(False, True), (True, False)])
def test_assignment_skips_unapproved_or_unavailable_workers(db_engine, approved, client_available):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "blocked", status="ready")
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET approved = :approved, client_available = :available WHERE id = 'blocked'"),
            {"approved": approved, "available": client_available},
        )

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(db_engine, "SELECT id FROM jobs") == []
    assert _asset_row(db_engine, "asset-1")["step_status"] == "waiting"

def test_drain_returns_unstarted_asset_for_next_assignment(db_engine):
    from marathon.server.db.worker_writes import drain_worker

    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "drain-asset", step_status="running")
    _job(db_engine, workflow_id, job_id="drain-job", asset_id="drain-asset", status="assigned")
    _worker(db_engine, "replacement", name="Replacement")

    with db_engine.begin() as connection:
        assert drain_worker(connection, "worker-1", NOW) is True
    assert _asset_row(db_engine, "drain-asset")["step_status"] == "waiting"
    assert _asset_row(db_engine, "drain-asset")["attempts"] == 0
    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assignment = _rows(
        db_engine,
        "SELECT jobs.worker_id FROM jobs JOIN job_assets ON job_assets.job_id = jobs.id "
        "WHERE job_assets.asset_id = 'drain-asset' AND jobs.status = 'assigned'",
    )
    assert assignment == [{"worker_id": "replacement"}]


UNC_SHARE = r"\\srv\media"


def _set_worker_platform(db_engine, worker_id: str, platform: str) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET platform = :platform WHERE id = :worker_id"),
            {"platform": platform, "worker_id": worker_id},
        )


def _set_share_result(db_engine, worker_id: str, reachable: bool) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO worker_share_reachability "
                "(worker_id, share_key, reachable, checked_at, expires_at) "
                "VALUES (:worker_id, :share_key, :reachable, :now, :expires_at)"
            ),
            {
                "worker_id": worker_id,
                "share_key": UNC_SHARE.casefold(),
                "reachable": reachable,
                "now": NOW,
                "expires_at": NOW + timedelta(minutes=5),
            },
        )


def test_assigns_unc_asset_to_reachable_worker(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={"path": UNC_SHARE + r"\a.mxf"})
    _worker(db_engine, "linux", name="A")
    _worker(db_engine, "windows", name="B")
    _set_worker_platform(db_engine, "linux", "Linux")
    _set_worker_platform(db_engine, "windows", "Windows")
    _set_share_result(db_engine, "windows", True)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _rows(db_engine, "SELECT worker_id FROM jobs") == [{"worker_id": "windows"}]


def test_pending_unc_checks_only_workers_that_can_translate_path(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={"path": UNC_SHARE + r"\a.mxf"})
    _worker(db_engine, "linux", name="A")
    _worker(db_engine, "windows", name="B")
    _set_worker_platform(db_engine, "linux", "Linux")
    _set_worker_platform(db_engine, "windows", "Windows")

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    requests = _rows(
        db_engine,
        "SELECT worker_id, path FROM worker_fs_requests WHERE purpose = 'share_check'",
    )
    assert requests == [{"worker_id": "windows", "path": UNC_SHARE}]
    assert _rows(db_engine, "SELECT id FROM jobs") == []
    assert _rows(db_engine, "SELECT id FROM log_lines WHERE workflow_id = :id", id=workflow_id) == []


def test_unreachable_unc_asset_logs_once_and_keeps_waiting(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, metadata={"path": UNC_SHARE + r"\a.mxf"})
    _worker(db_engine, "linux", name="A")
    _worker(db_engine, "windows", name="B")
    _set_worker_platform(db_engine, "linux", "Linux")
    _set_worker_platform(db_engine, "windows", "Windows")
    _set_share_result(db_engine, "windows", False)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _step(db_engine, assign_jobs, NOW + timedelta(seconds=1), EngineConfig()) == 0
    logs = _rows(
        db_engine,
        "SELECT level, module_id, job_id, text FROM log_lines WHERE workflow_id = :id ORDER BY id",
        id=workflow_id,
    )
    assert logs == [{
        "level": "warn",
        "module_id": "copy",
        "job_id": None,
        "text": f"Kein Worker erreicht {UNC_SHARE}",
    }]
    assert _asset_row(db_engine, "asset-1")["step_status"] == "waiting"
    assert _rows(db_engine, "SELECT id FROM jobs") == []


def test_open_share_check_suppresses_unreachable_log(db_engine):
    first_share = UNC_SHARE
    second_share = r"\\other\media"
    modules = [
        _module("watch", "watchfolder"),
        {**_module("copy", "copy_file"), "settings": {
            "target": {"location": "network", "path": second_share},
        }},
    ]
    workflow_id = _workflow(
        db_engine, modules, [_connection("watch", "success", "copy")]
    )
    _asset(db_engine, workflow_id, metadata={"path": first_share + r"\a.mxf"})
    _worker(db_engine, "windows")
    _set_worker_platform(db_engine, "windows", "Windows")
    _set_share_result(db_engine, "windows", False)
    with db_engine.begin() as connection:
        request_share_check(
            connection, "windows", second_share.casefold(), second_share, NOW
        )

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(
        db_engine,
        "SELECT text FROM log_lines WHERE workflow_id = :id",
        id=workflow_id,
    ) == []
    assert _rows(
        db_engine,
        "SELECT share_key FROM worker_fs_requests WHERE purpose = 'share_check'",
    ) == [{"share_key": second_share.casefold()}]


def test_local_asset_assignment_is_unchanged(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id)
    _worker(db_engine, "linux")
    _set_worker_platform(db_engine, "linux", "Linux")

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _rows(db_engine, "SELECT worker_id FROM jobs") == [{"worker_id": "linux"}]
    assert _rows(db_engine, "SELECT id FROM worker_fs_requests WHERE purpose = 'share_check'") == []


def test_busy_worker_without_result_still_gets_share_check(db_engine):
    workflow_id = _workflow(db_engine)
    _asset(db_engine, workflow_id, "active", step_status="running")
    _worker(db_engine, "busy", name="Busy")
    _set_worker_platform(db_engine, "busy", "Windows")
    _job(db_engine, workflow_id, job_id="active-job", asset_id="active", worker_id="busy")
    _asset(db_engine, workflow_id, "waiting", metadata={"path": UNC_SHARE + r"\a.mxf"}, list_position=2)

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 0
    assert _rows(
        db_engine,
        "SELECT worker_id, share_key FROM worker_fs_requests WHERE purpose = 'share_check'",
    ) == [{"worker_id": "busy", "share_key": UNC_SHARE.casefold()}]
    assert _rows(db_engine, "SELECT id FROM jobs WHERE id <> 'active-job'") == []


def test_parallel_batch_excludes_asset_on_unreachable_share(db_engine):
    workflow_id = _workflow(
        db_engine,
        [_module("watch", "watchfolder"), _module("copy", "copy_file")],
        [_connection("watch", "success", "copy")],
    )
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflow_modules SET settings = '{\"parallel\": 2}'::jsonb WHERE workflow_id = :id AND id = 'copy'"),
            {"id": workflow_id},
        )
    _asset(db_engine, workflow_id, "first", metadata={"path": UNC_SHARE + r"\a.mxf"}, list_position=1)
    other_share = r"\\other\media"
    _asset(db_engine, workflow_id, "second", metadata={"path": other_share + r"\b.mxf"}, list_position=2)
    _worker(db_engine, "windows")
    _set_worker_platform(db_engine, "windows", "Windows")
    _set_share_result(db_engine, "windows", True)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO worker_share_reachability "
                "(worker_id, share_key, reachable, checked_at, expires_at) "
                "VALUES ('windows', :share_key, false, :now, :expires_at)"
            ),
            {
                "share_key": other_share.casefold(),
                "now": NOW,
                "expires_at": NOW + timedelta(minutes=5),
            },
        )

    assert _step(db_engine, assign_jobs, NOW, EngineConfig()) == 1
    assert _rows(db_engine, "SELECT asset_id FROM job_assets") == [{"asset_id": "first"}]
    assert _asset_row(db_engine, "second")["step_status"] == "waiting"


def test_engine_tick_expires_share_checks_before_watch_scans(db_engine, monkeypatch):
    from marathon.server.engine import tick

    _worker(db_engine, "windows")
    _set_worker_platform(db_engine, "windows", "Windows")
    with db_engine.begin() as connection:
        request_share_check(connection, "windows", UNC_SHARE.casefold(), UNC_SHARE, NOW)
        connection.execute(
            text("UPDATE worker_fs_requests SET expires_at = :at WHERE purpose = 'share_check'"),
            {"at": NOW},
        )

    events = []
    expired_counts = []
    expire_checks = tick.expire_share_checks
    watch_scans = tick.run_watch_scans

    def record_expiry(connection, now):
        events.append("share_checks")
        expired_counts.append(expire_checks(connection, now))
        return expired_counts[-1]

    def record_watch_scans(connection, now, config):
        events.append("watch_scans")
        return watch_scans(connection, now, config)

    monkeypatch.setattr(tick, "expire_share_checks", record_expiry)
    monkeypatch.setattr(tick, "run_watch_scans", record_watch_scans)
    run_engine_tick(db_engine, NOW + timedelta(seconds=1), EngineConfig())

    assert events == ["share_checks", "watch_scans"]
    assert expired_counts == [1]
    assert _rows(db_engine, "SELECT id FROM worker_fs_requests WHERE purpose = 'share_check'") == []
    assert _rows(
        db_engine,
        "SELECT reachable FROM worker_share_reachability WHERE worker_id = 'windows' AND share_key = :share",
        share=UNC_SHARE.casefold(),
    ) == [{"reachable": False}]
