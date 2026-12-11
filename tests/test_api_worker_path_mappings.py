"""Worker path-mapping API integration tests."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from auth_helpers import sign_in
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from records import insert_records


fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
BUSY_DETAIL = "Worker arbeitet noch – erst pausieren und laufende Jobs und Scans abwarten"


@pytest.fixture
def api_client(db_engine, tmp_path):
    """Provide an authenticated admin API client."""
    insert_records(db_engine, fixed_now)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(app)
    with TestClient(app) as client:
        yield client


def _insert_worker(connection, worker_id="worker-test", platform=""):
    connection.execute(
        text(
            "INSERT INTO workers (id, name, status, capabilities, skills, online, platform) "
            "VALUES (:id, :name, 'stopped', :capabilities, :skills, true, :platform)"
        ).bindparams(bindparam("capabilities", type_=JSONB()), bindparam("skills", type_=JSONB())),
        {
            "id": worker_id,
            "name": worker_id,
            "capabilities": [],
            "skills": [],
            "platform": platform,
        },
    )


def _seed_mapping(connection, worker_id="worker-test", share=r"\\srv\old", local="/mnt/old"):
    connection.execute(
        text(
            "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
            "VALUES (:worker_id, :share, :share_key, :local, 0)"
        ),
        {"worker_id": worker_id, "share": share, "share_key": share.casefold(), "local": local},
    )


def test_get_empty_path_mappings(api_client, db_engine):
    with db_engine.begin() as connection:
        _insert_worker(connection)

    response = api_client.get("/api/v1/workers/worker-test/path-mappings")

    assert response.status_code == 200
    assert response.json() == {"worker_id": "worker-test", "platform": "", "mappings": []}


def test_put_path_mappings_normalizes_and_preserves_order(api_client, db_engine):
    with db_engine.begin() as connection:
        _insert_worker(connection, platform="Linux")
    mappings = [
        {"share": r" \\srv/media\ ", "local": "/mnt/media///"},
        {"share": r"\\files\archive", "local": "/data/archive"},
    ]

    response = api_client.put(
        "/api/v1/workers/worker-test/path-mappings", json={"mappings": mappings}
    )

    expected = {
        "worker_id": "worker-test",
        "platform": "Linux",
        "mappings": [
            {"share": r"\\srv\media", "local": "/mnt/media"},
            {"share": r"\\files\archive", "local": "/data/archive"},
        ],
    }
    assert response.status_code == 200
    assert response.json() == expected
    assert api_client.get("/api/v1/workers/worker-test/path-mappings").json() == expected
    with db_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT share, share_key, local, position FROM worker_path_mappings "
                "WHERE worker_id = 'worker-test' ORDER BY position"
            )
        ).mappings().all()
    assert [dict(row) for row in rows] == [
        {"share": r"\\srv\media", "share_key": r"\\srv\media".casefold(), "local": "/mnt/media", "position": 0},
        {"share": r"\\files\archive", "share_key": r"\\files\archive".casefold(), "local": "/data/archive", "position": 1},
    ]


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({"mappings": [{"share": "bad", "local": "/mnt/a"}]}, r"Freigabe muss die Form \\server\freigabe haben: bad"),
        ({"mappings": [{"share": r"\\srv\a", "local": "relative"}]}, "Pfad auf dem Worker muss absolut sein, z. B. /mnt/freigabe: relative"),
        ({"mappings": [{"share": r"\\srv\a", "local": "/mnt/a"}, {"share": r"\\SRV\A", "local": "/mnt/b"}]}, r"Freigabe doppelt: \\SRV\A"),
        ({"mappings": [{"share": r"\\srv\a", "local": "/mnt/a"}, {"share": r"\\srv\b", "local": "/mnt/a/sub"}]}, "Pfade auf dem Worker überschneiden sich: /mnt/a/sub"),
        ({}, "Ungültige Zuordnung"),
        ({"mappings": {}}, "Ungültige Zuordnung"),
        ({"mappings": [{"share": "bad"}]}, "Ungültige Zuordnung"),
    ],
)
def test_put_invalid_path_mappings_returns_parse_message(api_client, db_engine, payload, detail):
    with db_engine.begin() as connection:
        _insert_worker(connection)
        _seed_mapping(connection)

    response = api_client.put("/api/v1/workers/worker-test/path-mappings", json=payload)

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM worker_path_mappings WHERE worker_id = 'worker-test'")
        ).scalar_one() == 1


def test_non_admin_cannot_read_or_replace_path_mappings(db_engine, tmp_path):
    insert_records(db_engine, fixed_now)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(app, AuthUser("test-user", "user@test.local", "User", "user", "test-session"))
    with TestClient(app) as client:
        assert client.get("/api/v1/workers/worker-test/path-mappings").status_code == 403
        assert client.put(
            "/api/v1/workers/worker-test/path-mappings", json={"mappings": []}
        ).status_code == 403


def test_path_mapping_endpoints_return_not_found(api_client):
    get_response = api_client.get("/api/v1/workers/missing/path-mappings")
    assert get_response.status_code == 404
    assert get_response.json() == {"detail": "Worker nicht gefunden"}
    response = api_client.put("/api/v1/workers/missing/path-mappings", json={"mappings": []})
    assert response.status_code == 404
    assert response.json() == {"detail": "Worker nicht gefunden"}


def test_running_job_blocks_replacement_without_changing_mappings(api_client, db_engine):
    with db_engine.begin() as connection:
        _insert_worker(connection)
        _seed_mapping(connection)
        connection.execute(
            text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, worker_id) "
                "VALUES ('busy-job', 'wf-a', 'm2', 'running', 'worker-test')"
            )
        )

    response = api_client.put(
        "/api/v1/workers/worker-test/path-mappings", json={"mappings": []}
    )

    assert response.status_code == 409
    assert response.json() == {"detail": BUSY_DETAIL}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT share FROM worker_path_mappings WHERE worker_id = 'worker-test'")
        ).scalar_one() == r"\\srv\old"


def test_pending_scan_blocks_replacement(api_client, db_engine):
    with db_engine.begin() as connection:
        _insert_worker(connection)
        _seed_mapping(connection)
        connection.execute(
            text(
                "INSERT INTO worker_scan_requests "
                "(id, worker_id, workflow_id, module_id, module_name, next_scan_at, settings, expires_at) "
                "VALUES ('scan-busy', 'worker-test', 'wf-a', 'm2', 'Watch', now(), '{}'::jsonb, now() + interval '1 hour')"
            )
        )

    response = api_client.put(
        "/api/v1/workers/worker-test/path-mappings", json={"mappings": []}
    )

    assert response.status_code == 409
    assert response.json() == {"detail": BUSY_DETAIL}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT COUNT(*) FROM worker_path_mappings WHERE worker_id = 'worker-test'")
        ).scalar_one() == 1


def test_success_clears_only_worker_reachability_and_share_checks(api_client, db_engine):
    expires_at = fixed_now + timedelta(hours=1)
    with db_engine.begin() as connection:
        _insert_worker(connection, "worker-test")
        _insert_worker(connection, "worker-other")
        _seed_mapping(connection)
        for worker_id in ("worker-test", "worker-other"):
            connection.execute(
                text(
                    "INSERT INTO worker_share_reachability "
                    "(worker_id, share_key, reachable, checked_at, expires_at) "
                    "VALUES (:worker_id, 'share', true, :checked_at, :expires_at)"
                ),
                {"worker_id": worker_id, "checked_at": fixed_now, "expires_at": expires_at},
            )
        for request_id, worker_id, purpose in (
            ("check-this", "worker-test", "share_check"),
            ("listing-this", "worker-test", "listing"),
            ("check-other", "worker-other", "share_check"),
        ):
            connection.execute(
                text(
                    "INSERT INTO worker_fs_requests "
                    "(id, worker_id, path, include_files, expires_at, purpose, share_key) "
                    "VALUES (:id, :worker_id, '/tmp', false, :expires_at, :purpose, 'share')"
                ),
                {"id": request_id, "worker_id": worker_id, "expires_at": expires_at, "purpose": purpose},
            )

    response = api_client.put(
        "/api/v1/workers/worker-test/path-mappings",
        json={"mappings": [{"share": r"\\srv\new", "local": "/mnt/new"}]},
    )

    assert response.status_code == 200
    with db_engine.connect() as connection:
        reachability = connection.execute(
            text("SELECT worker_id FROM worker_share_reachability ORDER BY worker_id")
        ).scalars().all()
        requests = connection.execute(
            text("SELECT id FROM worker_fs_requests ORDER BY id")
        ).scalars().all()
    assert reachability == ["worker-other"]
    assert requests == ["check-other", "listing-this"]


def test_workers_list_includes_platform(api_client, db_engine):
    with db_engine.begin() as connection:
        _insert_worker(connection, platform="Linux")

    response = api_client.get("/api/v1/workers")

    assert response.status_code == 200
    worker = next(item for item in response.json() if item["id"] == "worker-test")
    assert worker["platform"] == "Linux"


def test_put_more_than_100_path_mappings_returns_validation_message(api_client, db_engine):
    with db_engine.begin() as connection:
        _insert_worker(connection)
    mappings = [
        {"share": rf"\\srv\share{index}", "local": f"/mnt/share{index}"}
        for index in range(101)
    ]

    response = api_client.put(
        "/api/v1/workers/worker-test/path-mappings", json={"mappings": mappings}
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Höchstens 100 Zuordnungen"}
