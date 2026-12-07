"""Local worker presence and tray-link API tests."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.worker_auth import hash_token


worker_token = "worker-token-local-test"
server_token = "server-token-local-test"
local_cookie = "marathon_local_worker"
presence_header = "X-Marathon-Worker-Presence"
local_worker_error = "Kein Marathon-Client auf diesem Rechner erkannt"
link_error = "Link ungültig oder abgelaufen. Bitte im Tray-Menü erneut „Mit diesem Browser verbinden“ wählen."


@pytest.fixture
def api_client(db_engine, tmp_path):
    """Create an authenticated API client with two enrolled local workers."""
    with db_engine.begin() as connection:
        for worker_id, worker_name, token in (
            ("local-1", "Rechner Eins", worker_token),
            ("local-2", "Rechner Zwei", "worker-token-local-2"),
        ):
            connection.execute(
                text(
                    "INSERT INTO workers (id, name, status, online, approved, token_hash) "
                    "VALUES (:id, :name, 'ready', true, true, :token_hash)"
                ),
                {"id": worker_id, "name": worker_name, "token_hash": hash_token(token)},
            )
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=static_dir, engine=db_engine, worker_token=server_token)
    sign_in(app)
    with TestClient(app, base_url="https://testserver") as client:
        yield client


def _worker_headers(token=worker_token):
    return {"Authorization": f"Bearer {token}"}


def _presence_token(client):
    response = client.post("/api/v1/worker/presence-token", headers=_worker_headers())
    assert response.status_code == 200, response.text
    return response.json()["presence_token"]


def _local_link(client):
    response = client.post("/api/v1/worker/local-link", headers=_worker_headers())
    assert response.status_code == 200, response.text
    return response.json()["url"].rsplit("token=", 1)[1]


def test_presence_token_is_hashed_and_resolves_worker(api_client, db_engine):
    before = datetime.now(timezone.utc)
    created = api_client.post("/api/v1/worker/presence-token", headers=_worker_headers())
    after = datetime.now(timezone.utc)

    assert created.status_code == 200
    data = created.json()
    assert data["expires_at"].endswith("Z")
    expires_at = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
    assert before + timedelta(seconds=300) <= expires_at <= after + timedelta(seconds=300)
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT token_hash, worker_id, purpose, expires_at FROM worker_ephemeral_tokens")
        ).mappings().one()
    assert stored["token_hash"] == hash_token(data["presence_token"])
    assert stored["token_hash"] != data["presence_token"]
    assert stored["worker_id"] == "local-1"
    assert stored["purpose"] == "presence"

    resolved = api_client.get("/api/v1/local-worker", headers={presence_header: data["presence_token"]})
    assert resolved.status_code == 200
    assert resolved.json() == {
        "worker_id": "local-1", "worker_name": "Rechner Eins", "online": True,
        "status": "ready", "approved": True,
    }


def test_expired_or_missing_local_worker_proof_returns_404(api_client, db_engine):
    token = _presence_token(api_client)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE worker_ephemeral_tokens SET expires_at = now() - interval '1 second' "
                 "WHERE token_hash = :token_hash"),
            {"token_hash": hash_token(token)},
        )

    expired = api_client.get("/api/v1/local-worker", headers={presence_header: token})
    missing = api_client.get("/api/v1/local-worker")
    assert expired.status_code == missing.status_code == 404
    assert expired.json() == missing.json() == {"detail": local_worker_error}


def test_local_link_exchange_is_one_time_and_sets_secure_cookie(api_client, db_engine):
    url = api_client.post("/api/v1/worker/local-link", headers=_worker_headers()).json()["url"]
    assert url.startswith("https://testserver/")
    token = url.rsplit("token=", 1)[1]
    assert url.endswith(f"/worker-presence?token={token}")

    missing = api_client.post("/api/v1/local-worker/exchange", json={})
    exchanged = api_client.post("/api/v1/local-worker/exchange", json={"token": token})
    repeated = api_client.post("/api/v1/local-worker/exchange", json={"token": token})
    assert missing.status_code == 401
    assert missing.json() == {"detail": link_error}
    assert exchanged.status_code == 200
    assert exchanged.json() == {"worker_id": "local-1", "worker_name": "Rechner Eins"}
    assert repeated.status_code == 401
    assert repeated.json() == {"detail": link_error}
    cookie = exchanged.headers["set-cookie"].casefold()
    assert f"{local_cookie}=" in cookie
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    session_token = api_client.cookies.get(local_cookie)
    with db_engine.connect() as connection:
        stored_tokens = {
            row["purpose"]: row
            for row in connection.execute(
                text("SELECT token_hash, purpose, consumed_at FROM worker_ephemeral_tokens WHERE worker_id = 'local-1'")
            ).mappings()
        }
    assert stored_tokens["local_link"]["token_hash"] == hash_token(token)
    assert stored_tokens["local_link"]["consumed_at"] is not None
    assert stored_tokens["local_session"]["token_hash"] == hash_token(session_token)
    assert token not in {row["token_hash"] for row in stored_tokens.values()}
    assert session_token not in {row["token_hash"] for row in stored_tokens.values()}


def test_expired_local_link_returns_401(api_client, db_engine):
    token = _local_link(api_client)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE worker_ephemeral_tokens SET expires_at = now() - interval '1 second' "
                 "WHERE token_hash = :token_hash"),
            {"token_hash": hash_token(token)},
        )

    response = api_client.post("/api/v1/local-worker/exchange", json={"token": token})
    assert response.status_code == 401
    assert response.json() == {"detail": link_error}


def test_cookie_resolves_worker_and_valid_header_takes_precedence(api_client):
    token = _local_link(api_client)
    exchanged = api_client.post("/api/v1/local-worker/exchange", json={"token": token})
    assert exchanged.status_code == 200

    from_cookie = api_client.get("/api/v1/local-worker")
    from_header = api_client.get(
        "/api/v1/local-worker", headers={presence_header: _presence_token_for_worker_two(api_client)}
    )
    from_invalid_header = api_client.get("/api/v1/local-worker", headers={presence_header: "invalid"})
    assert from_cookie.status_code == from_header.status_code == from_invalid_header.status_code == 200
    assert from_cookie.json()["worker_id"] == from_invalid_header.json()["worker_id"] == "local-1"
    assert from_header.json()["worker_id"] == "local-2"


def _presence_token_for_worker_two(client):
    response = client.post(
        "/api/v1/worker/presence-token", headers=_worker_headers("worker-token-local-2")
    )
    assert response.status_code == 200
    return response.json()["presence_token"]


def test_deleted_worker_with_presence_token_returns_404(api_client, db_engine):
    token = _presence_token(api_client)
    with db_engine.begin() as connection:
        connection.execute(text("DELETE FROM workers WHERE id = 'local-1'"))

    response = api_client.get("/api/v1/local-worker", headers={presence_header: token})
    assert response.status_code == 404
    assert response.json() == {"detail": local_worker_error}


def test_local_worker_requires_browser_authentication(api_client):
    api_client.app.dependency_overrides.pop(current_user, None)
    response = api_client.get("/api/v1/local-worker")
    assert response.status_code == 401
    assert response.json() == {"detail": "Nicht angemeldet"}


def test_worker_endpoints_require_worker_token(api_client):
    headers = {"Authorization": "Bearer invalid"}
    presence = api_client.post("/api/v1/worker/presence-token", headers=headers)
    local_link = api_client.post("/api/v1/worker/local-link", headers=headers)
    assert presence.status_code == local_link.status_code == 401
    assert presence.json() == local_link.json() == {"detail": "Worker-Token ungültig"}
