"""Database tests for engine-driven worker watchfolder scans."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from marathon.modules import load_catalog
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.worker_scan_requests import store_scan_result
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


def _scan(db_engine, now):
    with db_engine.begin() as connection:
        return run_watch_scans(connection, now)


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


def _store(db_engine, request, now, *, files=None, error=None):
    with db_engine.begin() as connection:
        assert store_scan_result(connection, request["id"], request["worker_id"], now, files, error)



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

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "server-worker"


def test_stopped_server_worker_uses_best_ranked_alternative(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=r"\\nas\media", worker_id=None)
        _worker(connection, "server-worker", status="stopped")
        _worker(connection, "rank-one", name="A", skills=["copy", "watchfolder"])
        _worker(connection, "rank-zero", name="Z", skills=["watchfolder", "copy"])

    assert _scan(db_engine, now) == 1
    assert _request(db_engine, workflow_id)["worker_id"] == "rank-zero"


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


def test_open_request_is_reused_and_its_updated_result_applied(db_engine):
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
    _store(db_engine, updated, result_at, files=[])
    assert _scan(db_engine, now + timedelta(seconds=8)) == 1
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT last_scan_at FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).scalar_one() == now + timedelta(seconds=8)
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


def test_finished_result_after_collection_is_kept_for_next_tick(db_engine, monkeypatch):
    from marathon.server.engine import watch_scan

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")

    _scan(db_engine, now)
    original_finished = watch_scan.finished_scan_requests
    completed = False

    def finish_after_collection(connection, scan_time):
        nonlocal completed
        requests = original_finished(connection, scan_time)
        if not completed:
            request = _request(db_engine, workflow_id)
            _store(db_engine, request, scan_time, files=[])
            completed = True
        return requests

    monkeypatch.setattr(watch_scan, "finished_scan_requests", finish_after_collection)
    due_again = now + timedelta(seconds=6)
    _scan(db_engine, due_again)
    applied_at = due_again + timedelta(seconds=1)
    _scan(db_engine, applied_at)

    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT last_scan_at FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch-1'"),
            {"id": workflow_id},
        ).scalar_one() == applied_at


@pytest.mark.parametrize(
    ("path", "worker_id", "selected_worker", "locality_worker_id"),
    [
        ("/mnt/in", "local-worker", "local-worker", "local-worker"),
        (r"\\nas\media", None, "server-worker", None),
    ],
)
def test_scan_result_creates_asset_with_correct_locality_and_new_count(
    db_engine, path, worker_id, selected_worker, locality_worker_id
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection, path=path, worker_id=worker_id)
        _worker(connection, selected_worker)

    file_path = path.rstrip("/\\") + ("/" if path.startswith("/") else "\\") + "clip.mxf"
    file = {"path": file_path, "size": 10, "mtime_ns": 1_000_000_000}
    _scan(db_engine, now)
    first_request = _request(db_engine, workflow_id)
    _store(db_engine, first_request, now + timedelta(seconds=1), files=[file])
    _scan(db_engine, now + timedelta(seconds=2))

    _scan(db_engine, now + timedelta(seconds=6))
    second_request = _request(db_engine, workflow_id)
    _store(db_engine, second_request, now + timedelta(seconds=7), files=[file])
    _scan(db_engine, now + timedelta(seconds=8))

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
    _store(db_engine, request, now + timedelta(seconds=1), error="Ordner nicht lesbar")
    _scan(db_engine, now + timedelta(seconds=2))
    assert "Ordner nicht lesbar" in _log_texts(db_engine, workflow_id)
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
    assert _request(db_engine, workflow_id) is None


def test_completed_result_for_stopped_workflow_is_discarded(db_engine):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        workflow_id = _workflow(connection)
        _worker(connection, "worker-a")

    _scan(db_engine, now)
    request = _request(db_engine, workflow_id)
    _store(db_engine, request, now + timedelta(seconds=1), files=[{"path": "/mnt/in/a", "size": 1, "mtime_ns": 1}])
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = false WHERE id = :id"), {"id": workflow_id})

    assert _scan(db_engine, now + timedelta(seconds=2)) == 1
    assert _request(db_engine, workflow_id) is None
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = :id"), {"id": workflow_id}
        ).scalar_one() == 0
