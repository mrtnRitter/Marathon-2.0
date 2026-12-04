"""Admin API tests for staging and cancelling signed updates."""

import json
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from auth_helpers import sign_in
from marathon.common.version import app_version
from marathon.packaging import build_package, load_or_create_signing_key, runtime_platform
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser


@pytest.fixture
def package_factory(tmp_path):
    key_path = tmp_path / "signing.pem"
    public_key = load_or_create_signing_key(key_path)
    source = tmp_path / "source.py"
    source.write_text("print('update')\n", encoding="utf-8")
    wheel = tmp_path / "example-1.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")

    def build(version=None, key=None):
        if version is None:
            major, minor, patch = (int(part) for part in app_version.split("."))
            version = f"{major}.{minor}.{patch + 1}"
        signing_key = key or key_path
        return build_package(
            {"marathon/source.py": source},
            [wheel],
            version,
            "a" * 40,
            signing_key,
            tmp_path / f"packages-{version}",
            datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            python=runtime_platform()[0], platforms=(runtime_platform()[1],),
        )

    return build, public_key


@pytest.fixture
def api_factory(db_engine, tmp_path):
    @contextmanager
    def open_client(role="prod", admin=True):
        static_dir = tmp_path / f"static-{role}-{admin}"
        static_dir.mkdir(exist_ok=True)
        (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
        update_dir = tmp_path / f"updates-{role}-{admin}"
        app = create_app(
            static_dir=static_dir,
            engine=db_engine,
            instance_role=role,
            update_dir=update_dir,
        )
        signed_in_user = AuthUser(
            "test-admin", "admin@test.local", "Test Admin", "admin" if admin else "user", "session"
        )
        sign_in(app, signed_in_user)
        with TestClient(app) as client:
            yield app, client, update_dir

    return open_client


def _insert_server_worker(db_engine, status="ready"):
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO workers (id, name, status, capabilities, skills, online) "
                "VALUES ('server-worker', 'Server', :status, :capabilities, :skills, true)"
            ).bindparams(bindparam("capabilities", type_=JSONB()), bindparam("skills", type_=JSONB())),
            {"status": status, "capabilities": [], "skills": []},
        )


def _worker_status(db_engine):
    with db_engine.connect() as connection:
        return connection.execute(text("SELECT status FROM workers WHERE id = 'server-worker'")).scalar_one_or_none()


def test_post_stages_package_and_get_shows_pending(api_factory, package_factory, db_engine):
    build, public_key = package_factory
    package_path = build()
    _insert_server_worker(db_engine)

    with api_factory() as (app, client, update_dir):
        app.state.trusted_keys = (public_key,)
        response = client.post(
            "/api/v1/update",
            content=package_path.read_bytes(),
            headers={"content-type": "application/octet-stream"},
        )

        assert response.status_code == 202, response.text
        assert response.json()["pending"]["state"] == "waiting"
        assert (update_dir / "staged" / "manifest.json").is_file()
        assert (update_dir / "staged" / "app").is_dir()
        assert (update_dir / "staged" / "wheels").is_dir()
        assert not list(update_dir.glob("upload-*.part"))
        state = json.loads((update_dir / "state.json").read_text(encoding="utf-8"))
        assert state["state"] == "waiting"
        assert state["requested_by"] == "admin@test.local"
        assert state["server_worker_status"] == "ready"
        assert _worker_status(db_engine) == "draining"
        assert client.get("/api/v1/update").json()["pending"]["version"] == response.json()["pending"]["version"]
        second = client.post("/api/v1/update", content=b"ignored")
        assert second.status_code == 409
        assert second.json()["detail"] == "Ein Update läuft bereits"


def test_post_rejects_dev_and_non_admin(api_factory, package_factory):
    build, public_key = package_factory
    package_path = build()

    with api_factory(role="dev") as (app, client, update_dir):
        app.state.trusted_keys = (public_key,)
        response = client.post("/api/v1/update", content=package_path.read_bytes())
        assert response.status_code == 409
        assert response.json()["detail"] == "Im Dev-Server werden keine Updates eingespielt"
        assert not list(update_dir.glob("upload-*.part"))

    with api_factory(admin=False) as (_, client, _):
        response = client.get("/api/v1/update")
        assert response.status_code == 403


def test_post_rejects_untrusted_key_without_staging(api_factory, package_factory):
    build, _ = package_factory
    package_path = build()

    with api_factory() as (app, client, update_dir):
        app.state.trusted_keys = ()
        response = client.post("/api/v1/update", content=package_path.read_bytes())
        assert response.status_code == 422
        assert response.json()["detail"] == "Paket ist nicht von einem vertrauenswürdigen Dev-Server signiert"
        assert not (update_dir / "staged").exists()
        assert not (update_dir / "state.json").exists()
        assert not list(update_dir.glob("upload-*.part"))


def test_post_rejects_version_not_newer(api_factory, package_factory):
    build, public_key = package_factory
    package_path = build(version=app_version)

    with api_factory() as (app, client, update_dir):
        app.state.trusted_keys = (public_key,)
        response = client.post("/api/v1/update", content=package_path.read_bytes())
        assert response.status_code == 422
        assert response.json()["detail"] == f"Version {app_version} ist nicht neuer als {app_version}"
        assert not (update_dir / "staged").exists()
        assert not (update_dir / "state.json").exists()


def test_post_rejects_oversized_upload_without_residue(api_factory, package_factory, monkeypatch):
    import marathon.packaging as packaging

    build, public_key = package_factory
    package_path = build()
    monkeypatch.setattr(packaging, "max_package_bytes", 4)

    with api_factory() as (app, client, update_dir):
        app.state.trusted_keys = (public_key,)
        response = client.post("/api/v1/update", content=package_path.read_bytes())
        assert response.status_code == 413
        assert response.json()["detail"] == "Paket ist größer als 500 MB"
        assert not list(update_dir.glob("upload-*.part"))
        assert not (update_dir / "state.json").exists()
        assert not (update_dir / "staged").exists()


def test_delete_waiting_update_restores_worker(api_factory, package_factory, db_engine):
    build, public_key = package_factory
    _insert_server_worker(db_engine)

    with api_factory() as (app, client, _):
        app.state.trusted_keys = (public_key,)
        assert client.post("/api/v1/update", content=build().read_bytes()).status_code == 202
        response = client.delete("/api/v1/update")
        assert response.status_code == 200
        assert response.json()["pending"] is None
        assert _worker_status(db_engine) == "ready"
        assert not (app.state.update_dir / "staged").exists()
        assert not (app.state.update_dir / "state.json").exists()


def test_delete_without_pending_update_returns_conflict(api_factory):
    with api_factory() as (_, client, _):
        response = client.delete("/api/v1/update")
        assert response.status_code == 409
        assert response.json()["detail"] == "Kein Update wartet"


def test_delete_installing_update_returns_conflict(api_factory):
    with api_factory() as (app, client, update_dir):
        update_dir.mkdir(parents=True)
        (update_dir / "state.json").write_text(json.dumps({"state": "installing"}), encoding="utf-8")
        response = client.delete("/api/v1/update")
        assert response.status_code == 409
        assert response.json()["detail"] == "Update wird bereits installiert"
        assert (update_dir / "state.json").exists()


def test_get_includes_last_result(api_factory):
    with api_factory() as (_, client, update_dir):
        update_dir.mkdir(parents=True)
        result = {
            "version": "2.1.0",
            "ok": True,
            "message": "Update auf 2.1.0 installiert",
            "finished_at": "2026-01-02T03:04:05Z",
        }
        (update_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")
        response = client.get("/api/v1/update")
        assert response.status_code == 200
        assert response.json()["last_result"] == result
