"""Development-server worker policy and health role tests."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api_worker_helpers import _row, _worker, headers, server_headers
from marathon.common.version import app_name, app_version
from marathon.server.app import create_app
from marathon.server.config import EngineConfig


@pytest.fixture
def role_clients(db_engine, tmp_path):
    """Build API clients for both instance roles on the migrated test database."""
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    clients = {}
    for role in ("dev", "prod"):
        app = create_app(
            static_dir=static_dir,
            engine=db_engine,
            worker_token="test-token",
            engine_config=EngineConfig(poll_timeout_s=1),
            instance_role=role,
        )
        clients[role] = TestClient(app)
    with clients["dev"], clients["prod"]:
        yield clients


def test_dev_enroll_rejects_without_creating_worker(role_clients, db_engine):
    with db_engine.connect() as connection:
        before = connection.execute(text("SELECT count(*) FROM workers")).scalar_one()

    response = role_clients["dev"].post(
        "/api/v1/worker/enroll",
        json={"hostname": "node", "platform": "linux", "client_version": "1.2.3"},
    )

    with db_engine.connect() as connection:
        after = connection.execute(text("SELECT count(*) FROM workers")).scalar_one()
    assert response.status_code == 403
    assert response.json() == {"detail": "Dev-Server nimmt keine Worker-Clients an"}
    assert after == before


def test_dev_rejects_worker_client_tokens_before_database_auth(role_clients, db_engine):
    _worker(db_engine, "worker-1")
    worker_before = _row(db_engine, "workers", "id", "worker-1")
    register_payload = {
        "worker_id": "worker-1", "name": "Worker", "client_version": "1.2.3",
        "capabilities": [], "protocol": 3,
    }

    register = role_clients["dev"].post(
        "/api/v1/worker/register", headers=headers, json=register_payload
    )
    poll = role_clients["dev"].post(
        "/api/v1/worker/poll", headers=headers, json={"worker_id": "worker-1"}
    )
    unknown = role_clients["dev"].post(
        "/api/v1/worker/register",
        headers={"Authorization": "Bearer unknown-token"},
        json=register_payload,
    )

    expected = {"detail": "Dev-Server nimmt keine Worker-Clients an"}
    assert (register.status_code, register.json()) == (403, expected)
    assert (poll.status_code, poll.json()) == (403, expected)
    assert (unknown.status_code, unknown.json()) == (403, expected)
    assert _row(db_engine, "workers", "id", "worker-1") == worker_before


def test_dev_allows_server_worker_and_prod_keeps_enrollment(role_clients, db_engine):
    server_register = role_clients["dev"].post(
        "/api/v1/worker/register",
        headers=server_headers,
        json={
            "worker_id": "server-worker", "name": "Server", "client_version": "1.2.3",
            "capabilities": [], "protocol": 3,
        },
    )
    assert server_register.status_code == 200
    assert server_register.json()["worker_id"] == "server-worker"

    enrollment = role_clients["prod"].post(
        "/api/v1/worker/enroll",
        json={"hostname": "node", "platform": "linux", "client_version": "1.2.3"},
    )
    assert enrollment.status_code == 200
    assert _row(db_engine, "workers", "id", enrollment.json()["worker_id"])["name"] == "node"


def test_health_reports_instance_role(role_clients):
    for role in ("dev", "prod"):
        response = role_clients[role].get("/api/v1/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok", "app": app_name, "version": app_version, "instance_role": role,
        }


def test_main_passes_configured_instance_role(tmp_path, monkeypatch):
    from marathon.server import __main__ as server_main

    config = SimpleNamespace(
        host="127.0.0.1", port=8080, engine=None, server_worker=None,
        worker_client=SimpleNamespace(require_admin_approval=True),
        edit_lock=SimpleNamespace(ttl_s=120), instance=SimpleNamespace(role="dev"),
        packages=SimpleNamespace(trusted_keys=("test-key",)),
    )
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").touch()
    app = SimpleNamespace(state=SimpleNamespace(restart_requested=False))
    received = {}
    monkeypatch.setattr(server_main, "load_server_config", lambda: config)
    monkeypatch.setattr(server_main, "default_static_dir", static_dir)
    monkeypatch.setattr(server_main, "create_app", lambda **kwargs: received.update(kwargs) or app)
    monkeypatch.setattr(server_main, "serve", lambda app, host, port: None)

    assert server_main.main() == 0
    assert received["instance_role"] == "dev"
    assert received["trusted_keys"] == ("test-key",)


def test_main_does_not_default_missing_instance_role_to_prod(tmp_path, monkeypatch):
    from marathon.server import __main__ as server_main

    config = SimpleNamespace(
        host="127.0.0.1", port=8080, engine=None, server_worker=None,
        worker_client=SimpleNamespace(require_admin_approval=True),
        edit_lock=SimpleNamespace(ttl_s=120), packages=SimpleNamespace(trusted_keys=()),
    )
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").touch()
    monkeypatch.setattr(server_main, "load_server_config", lambda: config)
    monkeypatch.setattr(server_main, "default_static_dir", static_dir)
    app = SimpleNamespace(state=SimpleNamespace(restart_requested=False))
    monkeypatch.setattr(server_main, "create_app", lambda **kwargs: app)
    monkeypatch.setattr(server_main, "serve", lambda app, host, port: None)

    with pytest.raises(AttributeError, match="instance"):
        server_main.main()
