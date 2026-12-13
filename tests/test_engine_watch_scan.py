"""Database tests for engine-driven worker watchfolder scans."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.worker_scan_requests import accept_scan_page, record_scan_error
from marathon.server.config import EngineConfig
from marathon.server.engine.tick import run_engine_tick
from marathon.server.engine.watch_scan import run_watch_scans


def _settings(path, worker_id=None, *, wait_s=5):
    location = "network" if path.startswith("\\\\") else "local"
    path_ref = {"location": location, "path": path}
    if worker_id is not None:
        path_ref["worker_id"] = worker_id
    return {"path": path_ref, "include": "", "exclude": "", "wait_s": wait_s, "recursive": False}


def _workflow(connection, *, path="/mnt/in", worker_id="worker-a", active=True, wait_s=5):
    workflow_id = f"wf-watch-{uuid4().hex[:12]}"
    spec = next(item for item in load_catalog() if item["id"] == "watchfolder")
    sync_module_types(connection, [spec])
    connection.execute(
        text("INSERT INTO workflows (id, name, active, current_version) VALUES (:id, :name, :active, 1)"),
        {"id": workflow_id, "name": workflow_id, "active": active},
    )
    connection.execute(
        text("INSERT INTO workflow_versions (workflow_id, version) VALUES (:id, 1)"), {"id": workflow_id}
    )
    connection.execute(
        text(
            "INSERT INTO workflow_modules "
            "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
            "VALUES (:workflow_id, 1, 'watch-1', 'watchfolder', 'Ingest', 0, 0, :settings)"
        ).bindparams(bindparam("settings", type_=JSONB)),
        {"workflow_id": workflow_id, "settings": _settings(path, worker_id, wait_s=wait_s)},
    )
    return workflow_id


def _worker(connection, worker_id, *, name=None, status="ready", online=True, approved=True,
            client_available=True, skills=None, capabilities=None):
    skill_list = skills if skills is not None else ["watchfolder"]
    capability_list = capabilities if capabilities is not None else ["watchfolder"]
    statement = text(
        "INSERT INTO workers "
        "(id, name, status, skills, capabilities, online, approved, client_available, client_version) "
        "VALUES (:id, :name, :status, :skills, :capabilities, :online, :approved, :client_available, '')"
    ).bindparams(bindparam("skills", type_=JSONB), bindparam("capabilities", type_=JSONB))
    connection.execute(statement, {
        "id": worker_id, "name": name or worker_id, "status": status, "skills": skill_list,
        "capabilities": capability_list, "online": online, "approved": approved,
        "client_available": client_available,
    })


def _set_worker_platform(connection, worker_id, platform):
    connection.execute(
        text("UPDATE workers SET platform = :platform WHERE id = :worker_id"),
        {"worker_id": worker_id, "platform": platform},
    )


def _add_mapping(connection, worker_id, share, local):
    connection.execute(
        text(
            "INSERT INTO worker_path_mappings "
            "(worker_id, share, share_key, local, position) "
            "VALUES (:worker_id, :share, :share_key, :local, 0)"
        ),
        {"worker_id": worker_id, "share": share, "share_key": share.casefold(), "local": local},
    )


def _add_reachability(connection, worker_id, share, reachable, now):
    connection.execute(
        text(
            "INSERT INTO worker_share_reachability "
            "(worker_id, share_key, reachable, checked_at, expires_at) "
            "VALUES (:worker_id, :share_key, :reachable, :now, :expires_at)"
        ),
        {
            "worker_id": worker_id,
            "share_key": share.casefold(),
            "reachable": reachable,
            "now": now,
            "expires_at": now + timedelta(seconds=300),
        },
    )


def _scan(db_engine, now, config=None):
    with db_engine.begin() as connection:
        if config is None:
            return run_watch_scans(connection, now)
        return run_watch_scans(connection, now, config)


def _request(db_engine, workflow_id):
    with db_engine.connect() as connection:
        return connection.execute(
            text("SELECT * FROM worker_scan_requests WHERE workflow_id = :workflow_id"),
            {"workflow_id": workflow_id},
        ).mappings().one_or_none()


def _log_texts(db_engine, workflow_id):
    with db_engine.connect() as connection:
        return list(connection.execute(
            text("SELECT text FROM log_lines WHERE workflow_id = :workflow_id AND module_id = 'watch-1' ORDER BY id"),
            {"workflow_id": workflow_id},
        ).scalars())


def _page(db_engine, request, now, *, files=None, done=True):
    with db_engine.begin() as connection:
        assert accept_scan_page(
            connection, request["id"], request["worker_id"], 0, files or [], done, now
        ) == "ok"


def _running_request(db_engine, request, now):
    _page(db_engine, request, now, done=False)
    return _request(db_engine, request["workflow_id"])



def test_draining_worker_log_says_it_accepts_no_new_jobs(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a", name="Render One", status="draining")

    assert _scan(db_engine, now) == 1
    assert "Render One nimmt keine neuen Jobs an" in _log_texts(db_engine, workflow_id)


def test_engine_tick_dispatches_due_watchfolder_scan(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")

    results = run_engine_tick(db_engine, now, EngineConfig())
    assert results["watch_scans"] == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "worker-a"
    assert list(results).index("watch_scans") == list(results).index("stopped") + 1


def test_network_watchfolder_prefers_ready_server_worker(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=r"\\nas\media", worker_id=None)
        _worker(connection, "server-worker")
        _worker(connection, "other-worker", skills=["watchfolder"], capabilities=["watchfolder"])
        _set_worker_platform(connection, "server-worker", "Windows")
        _set_worker_platform(connection, "other-worker", "Windows")
        _add_reachability(connection, "server-worker", r"\\nas\media", True, now)
        _add_reachability(connection, "other-worker", r"\\nas\media", True, now)

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "server-worker"


def test_stopped_server_worker_uses_best_ranked_alternative(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=r"\\nas\media", worker_id=None)
        _worker(connection, "server-worker", status="stopped")
        _worker(connection, "rank-one", name="A", skills=["copy", "watchfolder"])
        _worker(connection, "rank-zero", name="Z", skills=["watchfolder", "copy"])
        _set_worker_platform(connection, "rank-one", "Windows")
        _set_worker_platform(connection, "rank-zero", "Windows")
        _add_reachability(connection, "rank-one", r"\\nas\media", True, now)
        _add_reachability(connection, "rank-zero", r"\\nas\media", True, now)

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "rank-zero"


def test_network_watchfolder_chooses_reachable_worker_over_unmapped_server(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    share = r"\\srv\media"
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=share, worker_id=None)
        _worker(connection, "server-worker")
        _worker(connection, "worker-b")
        _set_worker_platform(connection, "server-worker", "Linux")
        _set_worker_platform(connection, "worker-b", "Windows")
        _add_reachability(connection, "worker-b", share, True, now)

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "worker-b"


def test_network_watchfolder_prefers_reachable_mapped_server_worker(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    share = r"\\srv\media"
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=share, worker_id=None)
        _worker(connection, "server-worker")
        _worker(connection, "worker-b")
        _set_worker_platform(connection, "server-worker", "Linux")
        _set_worker_platform(connection, "worker-b", "Windows")
        _add_mapping(connection, "server-worker", share, "/mnt/media")
        _add_reachability(connection, "server-worker", share, True, now)
        _add_reachability(connection, "worker-b", share, True, now)

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "server-worker"


def test_pending_network_reachability_requests_checks_without_scan_or_error(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    share = r"\\srv\media"
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=share, worker_id=None)
        _worker(connection, "server-worker")
        _worker(connection, "worker-b")
        _set_worker_platform(connection, "server-worker", "Linux")
        _set_worker_platform(connection, "worker-b", "Windows")
        _add_mapping(connection, "server-worker", share, "/mnt/media")

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id) is None
    assert _log_texts(db_engine, workflow_id) == []
    with db_engine.connect() as connection:
        checks = connection.execute(
            text("SELECT worker_id, path FROM worker_fs_requests WHERE purpose = 'share_check'")
        ).mappings().all()
    assert {(row["worker_id"], row["path"]) for row in checks} == {
        ("server-worker", "/mnt/media"),
        ("worker-b", share),
    }


def test_unreachable_network_workers_record_share_error(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    share = r"\\srv\media"
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=share, worker_id=None)
        _worker(connection, "server-worker")
        _worker(connection, "worker-b")
        _set_worker_platform(connection, "server-worker", "Linux")
        _set_worker_platform(connection, "worker-b", "Windows")
        _add_reachability(connection, "worker-b", share, False, now)

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id) is None
    assert f"Kein Worker erreicht {share}" in _log_texts(db_engine, workflow_id)


def test_local_watchfolder_uses_only_selected_worker_and_logs_offline(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, worker_id="local-worker")
        _worker(connection, "local-worker", name="Local", online=False)
        _worker(connection, "other-worker")

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id) is None
    assert "Local ist offline" in _log_texts(db_engine, workflow_id)


def test_deleted_local_worker_logs_missing_worker_or_path(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, worker_id="deleted-worker")

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id) is None
    assert "Worker oder Pfad existiert nicht mehr" in _log_texts(db_engine, workflow_id)



def test_local_watchfolder_without_worker_logs_selection_hint(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, worker_id=None)

    assert _scan(db_engine, now) == 0
    assert _log_texts(db_engine, workflow_id)[0].endswith(
        "Kein Rechner gewählt – „Auf diesen Rechner umstellen“ oder einen Worker wählen"
    )


def test_network_watchfolder_without_scannable_worker_logs_error(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=r"\\nas\media", worker_id=None)
        _worker(connection, "server-worker", online=False)

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id) is None
    assert "Kein Worker für den Watchfolder verfügbar" in _log_texts(db_engine, workflow_id)
    assert _scan(db_engine, now + timedelta(seconds=1)) == 0
    assert _log_texts(db_engine, workflow_id).count("Kein Worker für den Watchfolder verfügbar") == 1


def test_open_request_is_reused_and_its_updated_next_scan_at_applied(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")

    assert _scan(db_engine, now) == 1
    request = _request(db_engine, workflow_id)
    due_again = now + timedelta(seconds=6)
    assert _scan(db_engine, due_again) == 1
    updated = _request(db_engine, workflow_id)
    assert updated["id"] == request["id"]
    assert updated["next_scan_at"] == due_again + timedelta(seconds=5)

    result_at = now + timedelta(seconds=7)
    _page(db_engine, updated, result_at)
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT last_scan_at FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).scalar_one() == result_at
        assert connection.execute(
            text("SELECT COUNT(*) FROM worker_scan_requests WHERE id = :id"), {"id": request["id"]}
        ).scalar_one() == 0


def test_request_failure_does_not_abort_other_watch_modules(db_engine, monkeypatch):
    from marathon.server.engine import watch_scan

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        connection.execute(
            text(
                "INSERT INTO workflow_modules "
                "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
                "VALUES (:workflow_id, 1, 'watch-2', 'watchfolder', 'Second', 1, 0, :settings)"
            ).bindparams(bindparam("settings", type_=JSONB)),
            {"workflow_id": workflow_id, "settings": _settings("/mnt/other", "worker-a")},
        )
        _worker(connection, "worker-a")

    create_request = watch_scan.create_scan_request

    def fail_first_request(connection, worker_id, workflow_id_arg, module_id, *args):
        if module_id == "watch-1":
            raise RuntimeError("controlled request failure")
        return create_request(connection, worker_id, workflow_id_arg, module_id, *args)

    monkeypatch.setattr(watch_scan, "create_scan_request", fail_first_request)
    assert _scan(db_engine, now) == 2
    request = _request(db_engine, workflow_id)
    assert request["module_id"] == "watch-2"
    assert "Watchfolder-Scan konnte nicht angefordert werden" in _log_texts(db_engine, workflow_id)



@pytest.mark.parametrize(
    ("path", "worker_id", "selected_worker", "locality_worker_id"),
    [
        ("/mnt/in", "local-worker", "local-worker", "local-worker"),
        (r"\\nas\media", None, "server-worker", None),
    ],
)
def test_scan_page_creates_asset_with_correct_locality_and_new_count(
    db_engine, path, worker_id, selected_worker, locality_worker_id
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=path, worker_id=worker_id)
        _worker(connection, selected_worker)
        if path.startswith("\\\\"):
            _set_worker_platform(connection, selected_worker, "Windows")
            _add_reachability(connection, selected_worker, path, True, now)

    file_path = path.rstrip("/\\") + ("/" if path.startswith("/") else "\\") + "clip.mxf"
    file = {"path": file_path, "size": 10, "mtime_ns": 1_000_000_000}
    _scan(db_engine, now)
    first_request = _request(db_engine, workflow_id)
    _page(db_engine, first_request, now + timedelta(seconds=1), files=[file])

    _scan(db_engine, now + timedelta(seconds=6))
    second_request = _request(db_engine, workflow_id)
    _page(db_engine, second_request, now + timedelta(seconds=7), files=[file])

    with db_engine.connect() as connection:
        asset = connection.execute(
            text("SELECT locality_worker_id FROM assets WHERE workflow_id = :id"), {"id": workflow_id}
        ).mappings().one()
        assert asset["locality_worker_id"] == locality_worker_id
        assert connection.execute(
            text("SELECT last_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).scalar_one() == 1


def test_request_error_is_recorded_and_request_is_deleted(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")

    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    with db_engine.begin() as connection:
        assert record_scan_error(connection, request["id"], request["worker_id"], "Ordner nicht lesbar", now + timedelta(seconds=1)) == "ok"
    assert "Ordner nicht lesbar" in _log_texts(db_engine, workflow_id)
    assert _request(db_engine, workflow_id)["scan_state"] == "aborted"
    _scan(db_engine, now + timedelta(seconds=2))
    assert _request(db_engine, workflow_id) is None


def test_expired_request_logs_worker_and_path(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path="/mnt/watch")
        _worker(connection, "worker-a", name="Render One")

    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    expired_at = request["expires_at"] + timedelta(seconds=1)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE watch_modules SET next_scan_at = :later WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id, "later": expired_at + timedelta(seconds=10)},
        )
    assert _scan(db_engine, expired_at) == 1
    assert f"Render One antwortet nicht – Scan von /mnt/watch abgebrochen" in _log_texts(db_engine, workflow_id)
    assert _request(db_engine, workflow_id)["scan_state"] == "aborted"
    assert _scan(db_engine, expired_at + timedelta(seconds=1)) == 1
    assert _request(db_engine, workflow_id) is None


def test_deleted_workflow_silently_discards_running_scan(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")
    _scan(db_engine, now)
    _running_request(db_engine, _request(db_engine, workflow_id), now + timedelta(seconds=1))
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET active = false, deleted_at = :deleted_at WHERE id = :id"),
            {"id": workflow_id, "deleted_at": now + timedelta(seconds=2)},
        )

    _scan(db_engine, now + timedelta(seconds=2))

    assert _request(db_engine, workflow_id) is None
    assert _log_texts(db_engine, workflow_id) == []


def test_scan_page_for_stopped_workflow_is_discarded(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")

    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = false WHERE id = :id"), {"id": workflow_id})
        result = accept_scan_page(
            connection, request["id"], request["worker_id"], 0,
            [{"path": "/mnt/in/a", "size": 1, "mtime_ns": 1}], True, now + timedelta(seconds=1),
        )
    assert result == "inactive"
    assert _scan(db_engine, now + timedelta(seconds=2)) == 0
    assert _request(db_engine, workflow_id) is None
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :id"), {"id": workflow_id}
        ).scalar_one() == 0


@pytest.mark.parametrize(
    ("workflow_update", "worker_update", "reason"),
    [
        ("active = false", None, "Scan von /mnt/watch abgebrochen: Workflow gestoppt"),
        ("active = true, paused = true", None, "Scan von /mnt/watch abgebrochen: Workflow pausiert"),
        ("active = true, pausing = true", None, "Scan von /mnt/watch abgebrochen: Workflow pausiert"),
        (None, "status = 'stopping'", "Scan von /mnt/watch abgebrochen: Worker gestoppt"),
        (None, "status = 'stopped'", "Scan von /mnt/watch abgebrochen: Worker gestoppt"),
    ],
)
def test_running_scan_is_aborted_for_stop_or_pause(db_engine, workflow_update, worker_update, reason):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path="/mnt/watch")
        _worker(connection, "worker-a", name="Render One")
    _scan(db_engine, now)
    request = _running_request(db_engine, _request(db_engine, workflow_id), now + timedelta(seconds=1))
    with db_engine.begin() as connection:
        if workflow_update:
            connection.execute(text(f"UPDATE workflows SET {workflow_update} WHERE id = :id"), {"id": workflow_id})
        if worker_update:
            connection.execute(text(f"UPDATE workers SET {worker_update} WHERE id = 'worker-a'"))
    assert _scan(db_engine, now + timedelta(seconds=2)) == 1
    assert _request(db_engine, workflow_id)["scan_state"] == "aborted"
    assert reason in _log_texts(db_engine, workflow_id)


def test_running_scan_aborts_after_stale_heartbeat_but_not_fresh_heartbeat(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path="/mnt/watch")
        _worker(connection, "worker-a", name="Render One")
    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    _running_request(db_engine, request, now + timedelta(seconds=1))
    config = EngineConfig(scan_heartbeat_timeout_s=5)
    assert _scan(db_engine, now + timedelta(seconds=5), config) == 1
    assert _request(db_engine, workflow_id)["scan_state"] == "running"
    assert _scan(db_engine, now + timedelta(seconds=7), config) == 1
    assert _request(db_engine, workflow_id)["scan_state"] == "aborted"
    assert "Render One antwortet nicht – Scan von /mnt/watch abgebrochen" in _log_texts(db_engine, workflow_id)


@pytest.mark.parametrize(
    "worker_update",
    ["status = 'draining'", "online = false", "client_available = false"],
)
def test_worker_unavailability_does_not_abort_running_scan(db_engine, worker_update):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")
    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    _running_request(db_engine, request, now + timedelta(seconds=1))
    with db_engine.begin() as connection:
        connection.execute(text(f"UPDATE workers SET {worker_update} WHERE id = 'worker-a'"))
    assert _scan(db_engine, now + timedelta(seconds=2)) == 0
    assert _request(db_engine, workflow_id)["scan_state"] == "running"


def test_aborted_request_blocks_until_next_tick_then_is_deleted(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")
    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    _running_request(db_engine, request, now + timedelta(seconds=1))
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE watch_modules SET next_scan_at = :due WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id, "due": now + timedelta(seconds=1)},
        )
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET status = 'stopped' WHERE id = 'worker-a'"))
    _scan(db_engine, now + timedelta(seconds=2))
    aborted = _request(db_engine, workflow_id)
    assert aborted["id"] == request["id"]
    assert aborted["scan_state"] == "aborted"
    assert aborted["next_scan_at"] == request["next_scan_at"]
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET status = 'ready' WHERE id = 'worker-a'"))
        connection.execute(
            text("UPDATE watch_modules SET next_scan_at = :due WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id, "due": now + timedelta(seconds=3)},
        )
    _scan(db_engine, now + timedelta(seconds=3))
    replacement = _request(db_engine, workflow_id)
    assert replacement is not None
    assert replacement["id"] != request["id"]


def test_engine_tick_passes_scan_heartbeat_timeout(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path="/mnt/watch")
        _worker(connection, "worker-a", name="Render One")
    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    _running_request(db_engine, request, now + timedelta(seconds=1))
    results = run_engine_tick(db_engine, now + timedelta(seconds=4), EngineConfig(scan_heartbeat_timeout_s=2))
    assert results["watch_scans"] == 1
    assert _request(db_engine, workflow_id)["scan_state"] == "aborted"
    assert "Render One antwortet nicht – Scan von /mnt/watch abgebrochen" in _log_texts(db_engine, workflow_id)
