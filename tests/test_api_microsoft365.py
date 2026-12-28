"""Database-backed Microsoft 365 settings API tests."""

import base64
import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import sign_in
from marathon.server import config as server_config
from marathon.server import microsoft365
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.settings_writes import get_microsoft365_config, save_microsoft365_config, set_microsoft365_account


settings_path = "/api/v1/settings/microsoft365"
mail_path = "/api/v1/settings/mail"
callback_path = f"{settings_path}/callback"
client_id = "12345678-1234-1234-1234-123456789abc"
tenant_id = "tenant.onmicrosoft.com"


@pytest.fixture
def api_app(db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(server_config, "microsoft365_file", tmp_path / ".data" / "microsoft365.json", raising=False)
    microsoft365.clear_connection()
    app = create_app(engine=db_engine, static_dir=tmp_path)
    sign_in(app)
    return app


def _settings_body(**changes):
    result = {"tenant_id": tenant_id, "client_id": client_id, "client_secret": None}
    result.update(changes)
    return result


def _configure(db_engine, account=""):
    with db_engine.begin() as connection:
        save_microsoft365_config(connection, tenant_id=tenant_id, client_id=client_id)
        if account:
            set_microsoft365_account(connection, account)


def _id_token(account="Admin@Example.Test"):
    payload = base64.urlsafe_b64encode(json.dumps({"preferred_username": account}).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


def _authorization(client):
    response = client.get(f"{settings_path}/connect", follow_redirects=False)
    assert response.status_code == 302
    return response, parse_qs(urlparse(response.headers["location"]).query)


def test_microsoft365_endpoints_are_admin_only(db_engine):
    app = create_app(engine=db_engine)
    sign_in(app, AuthUser("test-user", "user@test.local", "Test User", "user", "user-session"))
    with TestClient(app) as client:
        responses = [
            client.get(mail_path), client.put(mail_path, json={"method": "smtp"}),
            client.get(settings_path), client.put(settings_path, json=_settings_body()),
            client.get(f"{settings_path}/connect"), client.get(callback_path, params={"state": "unknown"}),
            client.delete(f"{settings_path}/connection"),
        ]
    assert [response.status_code for response in responses] == [403] * len(responses)
    assert all(response.json() == {"detail": "Nur für Admins"} for response in responses)


def test_get_microsoft365_defaults(api_app):
    with TestClient(api_app) as client:
        response = client.get(settings_path)
    assert response.status_code == 200
    assert response.json() == {
        "tenant_id": "", "client_id": "", "secret_set": False,
        "redirect_uri": response.json()["redirect_uri"], "account": "", "connected": False, "error": None,
    }
    assert response.json()["redirect_uri"].endswith(callback_path)


def test_put_microsoft365_normalizes_and_never_returns_secret(api_app, tmp_path):
    secret = "client-secret-value"
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(
            tenant_id=" TENANT.ONMICROSOFT.COM ", client_id=f" {client_id.upper()} ", client_secret=secret
        ))
        fetched = client.get(settings_path)
    expected = {"tenant_id": tenant_id, "client_id": client_id, "secret_set": True,
                "redirect_uri": fetched.json()["redirect_uri"], "account": "", "connected": False, "error": None}
    assert response.status_code == fetched.status_code == 200
    assert response.json() == fetched.json() == expected
    assert secret not in response.text + fetched.text
    assert (tmp_path / ".data" / "microsoft365.json").read_text(encoding="utf-8") == json.dumps({"client_secret": secret})
    with api_app.state.engine.connect() as connection:
        stored = connection.execute(text("SELECT value FROM settings WHERE key = 'microsoft365'")).scalar_one()
    assert stored == {"tenant_id": tenant_id, "client_id": client_id, "account": ""}
    assert secret not in json.dumps(stored)


@pytest.mark.parametrize(("field", "value", "message"), [
    ("tenant_id", "bad tenant!", "Microsoft 365: Tenant-ID ungültig (ID oder Domain, z. B. firma.onmicrosoft.com)"),
    ("client_id", "not-a-guid", "Microsoft 365: Client-ID ungültig (Format 00000000-0000-0000-0000-000000000000)"),
    ("client_secret", "line1\nline2", "Microsoft 365: Client-Secret darf keinen Zeilenumbruch enthalten"),
    ("client_secret", "s" * 1025, "Microsoft 365: Client-Secret ist zu lang (max. 1024 Zeichen)"),
])
def test_put_microsoft365_rejects_invalid_values(api_app, field, value, message):
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(**{field: value}))
    assert response.status_code == 422
    assert response.json() == {"detail": message}


def test_client_secret_write_failure_returns_safe_server_error(api_app, monkeypatch):
    monkeypatch.setattr(microsoft365, "write_client_secret", lambda _secret: (_ for _ in ()).throw(OSError("disk error")))
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(client_secret="never-return-this"))
    assert response.status_code == 500
    assert response.json() == {"detail": "Microsoft 365: Client-Secret konnte nicht gespeichert werden"}
    assert "never-return-this" not in response.text


def test_microsoft365_file_writes_happen_after_database_commit(api_app, db_engine, tmp_path, monkeypatch):
    _configure(db_engine, "admin@example.test")
    secret_file = tmp_path / ".data" / "microsoft365.json"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text(json.dumps({"client_secret": "old-secret", "refresh_token": "old-token"}), encoding="utf-8")
    new_client_id = "87654321-4321-4321-4321-cba987654321"

    def fail_secret_write_after_commit(_secret):
        with db_engine.connect() as connection:
            config = get_microsoft365_config(connection)
        assert config.client_id == new_client_id
        raise OSError("disk error")

    monkeypatch.setattr(microsoft365, "write_client_secret", fail_secret_write_after_commit)
    with TestClient(api_app, raise_server_exceptions=False) as client:
        response = client.put(settings_path, json=_settings_body(client_id=new_client_id, client_secret="new-secret"))

    with db_engine.connect() as connection:
        config = get_microsoft365_config(connection)
    assert response.status_code == 500
    assert config.client_id == new_client_id
    assert config.account == ""
    assert json.loads(secret_file.read_text(encoding="utf-8")) == {"client_secret": "old-secret"}


def test_changed_client_id_disconnects_but_keeps_secret(api_app, db_engine, tmp_path):
    secret_file = tmp_path / ".data" / "microsoft365.json"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text(json.dumps({"client_secret": "keep-me", "refresh_token": "remove-me"}), encoding="utf-8")
    _configure(db_engine, "admin@example.test")
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(client_id="87654321-4321-4321-4321-cba987654321"))
    assert response.status_code == 200
    assert response.json()["account"] == ""
    assert response.json()["connected"] is False
    assert json.loads(secret_file.read_text(encoding="utf-8")) == {"client_secret": "keep-me"}


def test_mail_method_read_save_and_reject_invalid(api_app):
    with TestClient(api_app) as client:
        default = client.get(mail_path)
        saved = client.put(mail_path, json={"method": "microsoft365"})
        fetched = client.get(mail_path)
        invalid = client.put(mail_path, json={"method": "graph"})
    assert default.json() == {"method": "smtp"}
    assert saved.status_code == fetched.status_code == 200
    assert saved.json() == fetched.json() == {"method": "microsoft365"}
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Mailversand: Versandart muss smtp oder microsoft365 sein"}


def test_connect_without_configuration_returns_conflict_page(api_app):
    with TestClient(api_app) as client:
        response = client.get(f"{settings_path}/connect")
    assert response.status_code == 409
    assert "Microsoft 365: Tenant-ID, Client-ID und Client-Secret zuerst speichern" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_connect_redirect_contains_oauth_and_pkce_parameters(api_app, db_engine, tmp_path):
    _configure(db_engine)
    microsoft365.write_client_secret("test-client-secret")
    with TestClient(api_app) as client:
        response, params = _authorization(client)
    assert response.headers["cache-control"] == "no-store"
    assert urlparse(response.headers["location"]).path == f"/{tenant_id}/oauth2/v2.0/authorize"
    assert params["client_id"] == [client_id]
    assert params["response_type"] == ["code"]
    assert params["redirect_uri"][0].endswith(callback_path)
    assert params["response_mode"] == ["query"]
    assert params["scope"] == ["openid email offline_access https://graph.microsoft.com/Mail.Send"]
    assert len(params["state"][0]) > 20
    assert len(params["code_challenge"][0]) > 20
    assert params["code_challenge_method"] == ["S256"]
    assert params["prompt"] == ["select_account"]


def test_callback_success_sets_account_and_closes_popup(api_app, db_engine, monkeypatch):
    _configure(db_engine)
    microsoft365.write_client_secret("client-secret")
    requests = []
    def fake_request(method, url, headers, body, timeout_s):
        requests.append((method, url, timeout_s))
        return 200, json.dumps({"access_token": "access", "refresh_token": "refresh", "id_token": _id_token(), "expires_in": 3600}).encode()
    monkeypatch.setattr(microsoft365, "http_request", fake_request)
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        response = client.get(callback_path, params={"state": params["state"][0], "code": "auth-code"})
        settings = client.get(settings_path).json()
    assert response.status_code == 200
    assert "Verbunden als admin@example.test. Du kannst dieses Fenster schließen." in response.text
    assert "window.close()" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert settings["account"] == "admin@example.test" and settings["connected"] is True
    assert requests and 0 < requests[0][2] <= 10.0


def test_callback_state_is_one_time_and_unknown_state_is_rejected(api_app, db_engine):
    _configure(db_engine)
    microsoft365.write_client_secret("secret")
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        callback = client.get(callback_path, params={"state": params["state"][0], "error": "access_denied"})
        repeated = client.get(callback_path, params={"state": params["state"][0]})
        unknown = client.get(callback_path, params={"state": "unknown-state"})
    assert callback.status_code == 400
    assert repeated.status_code == unknown.status_code == 400
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in repeated.text
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in unknown.text


def test_callback_rejects_different_admin(api_app, db_engine):
    _configure(db_engine)
    microsoft365.write_client_secret("secret")
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        sign_in(api_app, AuthUser("other-admin", "other@test.local", "Other", "admin", "other-session"))
        response = client.get(callback_path, params={"state": params["state"][0], "code": "auth-code"})
    assert response.status_code == 400
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in response.text


def test_callback_escapes_and_redacts_microsoft_error(api_app, db_engine, monkeypatch):
    _configure(db_engine)
    microsoft365.write_client_secret("private-secret")
    monkeypatch.setattr(microsoft365, "new_pkce", lambda: ("private-verifier", "challenge"))
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        state = params["state"][0]
        error = f"denied<script>-private-secret-private-code-private-verifier-{state}"
        response = client.get(callback_path, params={"state": state, "code": "private-code", "error": error})
    assert response.status_code == 400
    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text
    assert all(value not in response.text for value in ("private-secret", "private-code", "private-verifier", state))
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_callback_token_failure_returns_502(api_app, db_engine, monkeypatch):
    _configure(db_engine)
    microsoft365.write_client_secret("secret")
    monkeypatch.setattr(microsoft365, "http_request", lambda *args: (400, b'{"error":"invalid_grant"}'))
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        response = client.get(callback_path, params={"state": params["state"][0], "code": "bad-code"})
    assert response.status_code == 502
    assert "Microsoft 365: Verbindung abgelaufen" in response.text


def test_delete_connection_keeps_client_secret(api_app, db_engine, tmp_path):
    secret_file = tmp_path / ".data" / "microsoft365.json"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text(json.dumps({"client_secret": "keep-secret", "refresh_token": "remove-token"}), encoding="utf-8")
    _configure(db_engine, "admin@example.test")
    with TestClient(api_app) as client:
        response = client.delete(f"{settings_path}/connection")
        fetched = client.get(settings_path).json()
    assert response.status_code == 204
    assert fetched["account"] == "" and fetched["connected"] is False
    assert json.loads(secret_file.read_text(encoding="utf-8")) == {"client_secret": "keep-secret"}


def test_callback_rejects_expired_state(api_app, db_engine, monkeypatch):
    from marathon.server.api import microsoft365 as api_microsoft365

    _configure(db_engine)
    microsoft365.write_client_secret("secret")
    now = [api_microsoft365.monotonic()]
    monkeypatch.setattr(api_microsoft365, "monotonic", lambda: now[0])
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        now[0] += 600
        response = client.get(callback_path, params={"state": params["state"][0], "error": "access_denied"})
    assert response.status_code == 400
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in response.text


def test_connect_discards_oldest_when_more_than_twenty_are_open(api_app, db_engine):
    _configure(db_engine)
    microsoft365.write_client_secret("secret")
    with TestClient(api_app) as client:
        _, first_params = _authorization(client)
        for _ in range(20):
            response = client.get(f"{settings_path}/connect", follow_redirects=False)
            assert response.status_code == 302
        expired = client.get(callback_path, params={"state": first_params["state"][0], "error": "access_denied"})
    assert expired.status_code == 400
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in expired.text
