"""Worker scan request polling and paged API tests."""
from datetime import datetime, timedelta, timezone
from time import monotonic
import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from api_worker_helpers import _headers, _worker, _workflow, api_client
from marathon.server.config import EngineConfig
from marathon.server.db.worker_scan_requests import create_scan_request

def _settings(path="/watch"):
    location = "network" if path.startswith("\\\\") else "local"
    path_ref = {"location": location, "path": path}
    if location == "local":
        path_ref["worker_id"] = "worker-1"
    return {"path": path_ref, "include": "mxf", "exclude": "tmp", "wait_s": 5, "recursive": True}

def _create_request(db_engine, *, worker_id="worker-1", module_id="watch", expires_in_s=60, path="/watch"):
    _worker(db_engine, worker_id)
    workflow_id = _workflow(db_engine)
    now = datetime.now(timezone.utc)
    settings = _settings(path)
    with db_engine.begin() as connection:
        request_id = create_scan_request(connection, worker_id, workflow_id, module_id, "Watch", now, settings, now)
        connection.execute(text("UPDATE workflows SET active = true WHERE id = :id"), {"id": workflow_id})
        connection.execute(text("UPDATE workflow_modules SET settings = :settings WHERE workflow_id = :id AND id = 'watch'").bindparams(bindparam("settings", type_=JSONB)), {"id": workflow_id, "settings": settings})
        connection.execute(text("INSERT INTO watch_modules (workflow_id, module_id, next_scan_at) VALUES (:id, 'watch', :now) ON CONFLICT DO NOTHING"), {"id": workflow_id, "now": now})
        if expires_in_s != 60:
            connection.execute(text("UPDATE worker_scan_requests SET expires_at = :expires_at WHERE id = :id"), {"id": request_id, "expires_at": now + timedelta(seconds=expires_in_s)})
    return request_id

def _configure_path_mapping(db_engine, platform, worker_id="worker-1"):
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET platform = :platform WHERE id = :worker_id"), {"platform": platform, "worker_id": worker_id})
        connection.execute(
            text(
                "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
                "VALUES (:worker_id, :share, :share_key, :local, 0)"
            ),
            {"worker_id": worker_id, "share": r"\\srv\media", "share_key": r"\\srv\media".casefold(), "local": "/mnt/media"},
        )


def _poll(api_client, worker_id="worker-1"):
    return api_client.post("/api/v1/worker/poll", headers=_headers(worker_id), json={"worker_id": worker_id, "availability_revision": 0})

def _post_page(api_client, request_id, payload, worker_id="worker-1"):
    return api_client.post(f"/api/v1/worker/scan-requests/{request_id}/pages", headers=_headers(worker_id), json=payload)

def _heartbeat(api_client, request_id, worker_id="worker-1"):
    return api_client.post(f"/api/v1/worker/scan-requests/{request_id}/heartbeat", headers=_headers(worker_id))

def _request(db_engine, request_id):
    with db_engine.connect() as connection:
        return connection.execute(text("SELECT * FROM worker_scan_requests WHERE id = :id"), {"id": request_id}).mappings().one_or_none()

def test_poll_returns_scan_immediately_and_omits_empty_scan(api_client, db_engine):
    request_id = _create_request(db_engine)
    started = monotonic()
    response = _poll(api_client)
    assert response.status_code == 200
    assert response.json()["scan"] == [{"id": request_id, "path": "/watch", "recursive": True, "include": [".mxf"], "exclude": [".tmp"], "page_files": 5000, "heartbeat_s": 20}]
    assert monotonic() - started < 0.8
    empty = _poll(api_client)
    assert empty.status_code == 200 and "scan" not in empty.json()

def test_scan_pages_are_applied_once_and_done_deletes_request(api_client, db_engine):
    request_id = _create_request(db_engine)
    files = [{"path": "/watch/one.mxf", "size": 42, "mtime_ns": 7}]
    page = {"seq": 0, "files": files, "done": False}
    response = _post_page(api_client, request_id, page)
    assert response.status_code == 200 and response.json() == {"ok": True}
    first = _request(db_engine, request_id)
    scan_no = first["scan_no"]
    assert first["next_seq"] == 1 and first["scan_state"] == "running"
    assert _post_page(api_client, request_id, page).status_code == 200
    with db_engine.connect() as connection:
        rows = connection.execute(text("SELECT path, last_scan_no FROM watch_files WHERE workflow_id = :workflow_id AND module_id = 'watch'"), {"workflow_id": first["workflow_id"]}).all()
    assert rows == [("/watch/one.mxf", scan_no)]
    complete = _post_page(api_client, request_id, {"seq": 1, "files": [], "done": True})
    assert complete.status_code == 200 and complete.json() == {"ok": True}
    assert _request(db_engine, request_id) is None
    with db_engine.connect() as connection:
        state = connection.execute(text("SELECT last_scan_at, run_new_count FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch'"), {"id": first["workflow_id"]}).one()
    assert state.last_scan_at is not None and state.run_new_count == 0

def test_scan_gap_aborts_but_preserves_accepted_page(api_client, db_engine):
    request_id = _create_request(db_engine)
    assert _post_page(api_client, request_id, {"seq": 0, "files": [{"path": "/watch/kept.mxf", "size": 1, "mtime_ns": 2}], "done": False}).status_code == 200
    gap = _post_page(api_client, request_id, {"seq": 2, "files": [], "done": False})
    assert gap.status_code == 409 and gap.json() == {"detail": "Scan abgebrochen: Seitenfolge unvollständig"}
    row = _request(db_engine, request_id)
    assert row["scan_state"] == "aborted"
    with db_engine.connect() as connection:
        files = connection.execute(text("SELECT path FROM watch_files WHERE workflow_id = :id AND module_id = 'watch'"), {"id": row["workflow_id"]}).scalars().all()
        error = connection.execute(text("SELECT last_error FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch'"), {"id": row["workflow_id"]}).scalar_one()
    assert files == ["/watch/kept.mxf"] and error == "Seitenfolge unvollständig"
    again = _post_page(api_client, request_id, {"seq": 0, "files": [], "done": False})
    assert again.status_code == 409 and again.json() == {"detail": "Scan nicht mehr aktiv"}

def test_scan_error_aborts_and_records_module_error(api_client, db_engine):
    request_id = _create_request(db_engine)
    response = _post_page(api_client, request_id, {"error": "  Ordner nicht lesbar  "})
    assert response.status_code == 200 and response.json() == {"ok": True}
    row = _request(db_engine, request_id)
    assert row["scan_state"] == "aborted"
    with db_engine.connect() as connection:
        error = connection.execute(text("SELECT last_error FROM watch_modules WHERE workflow_id = :id AND module_id = 'watch'"), {"id": row["workflow_id"]}).scalar_one()
    assert error == "Ordner nicht lesbar"

def test_scan_heartbeat_updates_timestamp(api_client, db_engine):
    request_id = _create_request(db_engine)
    response = _heartbeat(api_client, request_id)
    assert response.status_code == 200 and response.json() == {"ok": True}
    assert _request(db_engine, request_id)["last_heartbeat_at"] is not None

@pytest.mark.parametrize("payload", [[], {}, {"seq": True, "files": [], "done": False}, {"seq": -1, "files": [], "done": False}, {"seq": 0, "files": "x", "done": False}, {"seq": 0, "files": [], "done": 1}, {"seq": 0, "files": [{"path": "", "size": 0, "mtime_ns": 0}], "done": False}, {"seq": 0, "files": [{"path": "x" * 4097, "size": 0, "mtime_ns": 0}], "done": False}, {"seq": 0, "files": [{"path": "/a", "size": True, "mtime_ns": 0}], "done": False}, {"seq": 0, "files": [{"path": "/a", "size": 0, "mtime_ns": -1}], "done": False}, {"seq": 0, "files": [{"path": "/a", "size": 0, "mtime_ns": 0, "extra": 1}], "done": False}, {"seq": 0, "files": [{} for _ in range(5001)], "done": False}, {"error": "   "}, {"error": "x" * 501}, {"error": 1}, {"seq": 0, "files": [], "done": False, "extra": True}])
def test_scan_pages_reject_invalid_payload(api_client, db_engine, payload):
    response = _post_page(api_client, _create_request(db_engine), payload)
    assert response.status_code == 422
    assert response.json() == {"detail": "Ungültiges Anfrageergebnis"}

def test_scan_page_uses_configured_file_limit(api_client, db_engine):
    api_client.app.state.engine_config = EngineConfig(scan_page_files=2)
    request_id = _create_request(db_engine)
    files = [{"path": f"/watch/{index}.mxf", "size": index, "mtime_ns": index} for index in range(3)]

    response = _post_page(api_client, request_id, {"seq": 0, "files": files, "done": False})

    assert response.status_code == 422
    assert response.json() == {"detail": "Ungültiges Anfrageergebnis"}

def test_scan_page_unknown_and_foreign_requests_return_not_found(api_client, db_engine):
    _worker(db_engine)
    unknown = _post_page(api_client, "scr_unknown", {"seq": 0, "files": [], "done": True})
    assert unknown.status_code == 404 and unknown.json() == {"detail": "Anfrage unbekannt"}
    _worker(db_engine, "worker-2")
    foreign_id = _create_request(db_engine, worker_id="worker-2")
    foreign = _post_page(api_client, foreign_id, {"seq": 0, "files": [], "done": True})
    assert foreign.status_code == 404 and foreign.json() == {"detail": "Anfrage unbekannt"}

def test_heartbeat_unknown_foreign_and_aborted_requests(api_client, db_engine):
    _worker(db_engine)
    assert _heartbeat(api_client, "scr_unknown").status_code == 404
    _worker(db_engine, "worker-2")
    foreign_id = _create_request(db_engine, worker_id="worker-2")
    assert _heartbeat(api_client, foreign_id).status_code == 404
    aborted_id = _create_request(db_engine, module_id="aborted")
    assert _post_page(api_client, aborted_id, {"error": "unreadable"}).status_code == 200
    for response in (_heartbeat(api_client, aborted_id), _post_page(api_client, aborted_id, {"seq": 0, "files": [], "done": False})):
        assert response.status_code == 409 and response.json() == {"detail": "Scan nicht mehr aktiv"}

def test_inactive_workflow_deletes_request_without_applying_page(api_client, db_engine):
    request_id = _create_request(db_engine)
    row = _request(db_engine, request_id)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = false WHERE id = :id"), {"id": row["workflow_id"]})
    response = _post_page(api_client, request_id, {"seq": 0, "files": [{"path": "/watch/no.mxf", "size": 1, "mtime_ns": 1}], "done": False})
    assert response.status_code == 409 and response.json() == {"detail": "Scan nicht mehr aktiv"}
    assert _request(db_engine, request_id) is None
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM watch_files WHERE workflow_id = :id AND module_id = 'watch'"), {"id": row["workflow_id"]}).scalar_one() == 0

def test_inactive_workflow_heartbeat_deletes_request(api_client, db_engine):
    request_id = _create_request(db_engine)
    row = _request(db_engine, request_id)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workflows SET active = false WHERE id = :id"), {"id": row["workflow_id"]})
    response = _heartbeat(api_client, request_id)
    assert response.status_code == 409 and response.json() == {"detail": "Scan nicht mehr aktiv"}
    assert _request(db_engine, request_id) is None


def test_poll_translates_scan_path_for_linux_worker(api_client, db_engine):
    _configure_path_mapping(db_engine, "Linux")
    request_id = _create_request(db_engine, path=r"\\srv\media\in")

    response = _poll(api_client)

    assert response.status_code == 200
    assert response.json()["scan"][0]["id"] == request_id
    assert response.json()["scan"][0]["path"] == "/mnt/media/in"


def test_poll_preserves_scan_path_for_windows_worker(api_client, db_engine):
    _configure_path_mapping(db_engine, "Windows")
    request_id = _create_request(db_engine, path=r"\\srv\media\in")

    response = _poll(api_client)

    assert response.status_code == 200
    assert response.json()["scan"][0]["id"] == request_id
    assert response.json()["scan"][0]["path"] == r"\\srv\media\in"


def test_scan_page_translates_linux_worker_path_before_storage(api_client, db_engine):
    _configure_path_mapping(db_engine, "Linux")
    request_id = _create_request(db_engine)
    request = _request(db_engine, request_id)
    path = "/mnt/media/in/a.mxf"

    response = _post_page(api_client, request_id, {
        "seq": 0, "files": [{"path": path, "size": 42, "mtime_ns": 7}], "done": False,
    })

    assert response.status_code == 200
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT path FROM watch_files WHERE workflow_id = :id AND module_id = 'watch'"),
            {"id": request["workflow_id"]},
        ).scalars().all()
    assert stored == [r"\\srv\media\in\a.mxf"]


def test_scan_page_preserves_local_path_outside_mapping(api_client, db_engine):
    _configure_path_mapping(db_engine, "Linux")
    request_id = _create_request(db_engine)
    request = _request(db_engine, request_id)
    path = "/srv/local/in/a.mxf"

    response = _post_page(api_client, request_id, {
        "seq": 0, "files": [{"path": path, "size": 42, "mtime_ns": 7}], "done": False,
    })

    assert response.status_code == 200
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT path FROM watch_files WHERE workflow_id = :id AND module_id = 'watch'"),
            {"id": request["workflow_id"]},
        ).scalars().all()
    assert stored == [path]


def test_scan_page_preserves_windows_worker_path(api_client, db_engine):
    _configure_path_mapping(db_engine, "Windows")
    request_id = _create_request(db_engine)
    request = _request(db_engine, request_id)
    path = "/mnt/media/in/a.mxf"

    response = _post_page(api_client, request_id, {
        "seq": 0, "files": [{"path": path, "size": 42, "mtime_ns": 7}], "done": False,
    })

    assert response.status_code == 200
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT path FROM watch_files WHERE workflow_id = :id AND module_id = 'watch'"),
            {"id": request["workflow_id"]},
        ).scalars().all()
    assert stored == [path]
