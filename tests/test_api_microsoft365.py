"""Database-backed Microsoft 365 settings API tests."""

import base64
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import sign_in
from marathon.server import config as server_config
from marathon.server import microsoft365
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser
from marathon.server.api.deps import current_user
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
    result = {"tenant_id": tenant_id, "client_id": client_id}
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
            client.delete(f"{settings_path}/certificate"),
        ]
    assert [response.status_code for response in responses] == [403] * len(responses)
    assert all(response.json() == {"detail": "Nur für Admins"} for response in responses)


def test_get_microsoft365_defaults(api_app):
    with TestClient(api_app) as client:
        response = client.get(settings_path)
    assert response.status_code == 200
    assert response.json() == {
        "tenant_id": "", "client_id": "",
        "redirect_uri": response.json()["redirect_uri"], "account": "", "connected": False, "error": None,
        "certificate": None, "pending_certificate": None,
    }
    assert response.json()["redirect_uri"].endswith(callback_path)


def test_put_microsoft365_normalizes_ids_and_ignores_extra_fields(api_app, tmp_path):
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(
            tenant_id=" TENANT.ONMICROSOFT.COM ", client_id=f" {client_id.upper()} ",
            ignored="not stored",
        ))
        fetched = client.get(settings_path)
    expected = {"tenant_id": tenant_id, "client_id": client_id,
                "redirect_uri": fetched.json()["redirect_uri"], "account": "", "connected": False,
                "error": None, "certificate": None, "pending_certificate": None}
    assert response.status_code == fetched.status_code == 200
    assert response.json() == fetched.json() == expected
    assert json.loads((tmp_path / ".data" / "microsoft365.json").read_text(encoding="utf-8")) == {}
    with api_app.state.engine.connect() as connection:
        stored = connection.execute(text("SELECT value FROM settings WHERE key = 'microsoft365'")).scalar_one()
    assert stored == {"tenant_id": tenant_id, "client_id": client_id, "account": ""}


@pytest.mark.parametrize(("field", "value", "message"), [
    ("tenant_id", "bad tenant!", "Microsoft 365: Tenant-ID ungültig (ID oder Domain, z. B. firma.onmicrosoft.com)"),
    ("client_id", "not-a-guid", "Microsoft 365: Client-ID ungültig (Format 00000000-0000-0000-0000-000000000000)"),
])
def test_put_microsoft365_rejects_invalid_ids(api_app, field, value, message):
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(**{field: value}))
    assert response.status_code == 422
    assert response.json() == {"detail": message}


def test_changed_client_id_disconnects_but_keeps_certificate(api_app, db_engine):
    microsoft365.generate_certificate(1)
    _configure(db_engine, "admin@example.test")
    with TestClient(api_app) as client:
        response = client.put(settings_path, json=_settings_body(client_id="87654321-4321-4321-4321-cba987654321"))
    assert response.status_code == 200
    assert response.json()["account"] == ""
    assert response.json()["connected"] is False
    assert response.json()["certificate"] is not None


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
    assert "Microsoft 365: Tenant-ID, Client-ID und Zertifikat zuerst einrichten" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_connect_redirect_contains_oauth_and_pkce_parameters(api_app, db_engine, tmp_path):
    _configure(db_engine)
    microsoft365.generate_certificate(1)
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
    microsoft365.generate_certificate(1)
    requests = []
    def fake_request(method, url, headers, body, timeout_s):
        requests.append((method, url, timeout_s, body))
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
    form = parse_qs(requests[0][3].decode())
    assert form["client_assertion_type"] == ["urn:ietf:params:oauth:client-assertion-type:jwt-bearer"]
    assert form["client_assertion"]
    assert set(form) == {"grant_type", "client_id", "client_assertion_type", "client_assertion", "code", "redirect_uri", "code_verifier", "scope"}


def test_callback_state_is_one_time_and_unknown_state_is_rejected(api_app, db_engine):
    _configure(db_engine)
    microsoft365.generate_certificate(1)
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
    microsoft365.generate_certificate(1)
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        sign_in(api_app, AuthUser("other-admin", "other@test.local", "Other", "admin", "other-session"))
        response = client.get(callback_path, params={"state": params["state"][0], "code": "auth-code"})
    assert response.status_code == 400
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in response.text


def test_callback_escapes_and_redacts_microsoft_error(api_app, db_engine, monkeypatch):
    _configure(db_engine)
    microsoft365.generate_certificate(1)
    monkeypatch.setattr(microsoft365, "new_pkce", lambda: ("private-verifier", "challenge"))
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        state = params["state"][0]
        error = f"denied<script>-private-code-private-verifier-{state}"
        response = client.get(callback_path, params={"state": state, "code": "private-code", "error": error})
    assert response.status_code == 400
    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text
    assert all(value not in response.text for value in ("private-code", "private-verifier", state))
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_callback_token_failure_returns_502(api_app, db_engine, monkeypatch):
    _configure(db_engine)
    microsoft365.generate_certificate(1)
    monkeypatch.setattr(microsoft365, "http_request", lambda *args: (400, b'{"error":"invalid_grant"}'))
    with TestClient(api_app) as client:
        _, params = _authorization(client)
        response = client.get(callback_path, params={"state": params["state"][0], "code": "bad-code"})
    assert response.status_code == 502
    assert "Microsoft 365: Verbindung abgelaufen" in response.text


def test_delete_connection_keeps_certificate(api_app, db_engine):
    microsoft365.generate_certificate(1)
    microsoft365._update_data_bounded("refresh_token", "remove-token", 10.0)
    _configure(db_engine, "admin@example.test")
    with TestClient(api_app) as client:
        response = client.delete(f"{settings_path}/connection")
        fetched = client.get(settings_path).json()
    assert response.status_code == 204
    assert fetched["account"] == "" and fetched["connected"] is False
    assert microsoft365.certificate_is_set()


def test_callback_rejects_expired_state(api_app, db_engine, monkeypatch):
    from marathon.server.api import microsoft365 as api_microsoft365

    _configure(db_engine)
    microsoft365.generate_certificate(1)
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
    microsoft365.generate_certificate(1)
    with TestClient(api_app) as client:
        _, first_params = _authorization(client)
        for _ in range(20):
            response = client.get(f"{settings_path}/connect", follow_redirects=False)
            assert response.status_code == 302
        expired = client.get(callback_path, params={"state": first_params["state"][0], "error": "access_denied"})
    assert expired.status_code == 400
    assert "Anmeldung abgelaufen – bitte erneut verbinden" in expired.text


@pytest.mark.parametrize("years", [True, "1", 1.0])
def test_certificate_generation_rejects_coerced_years(api_app, years):
    with TestClient(api_app) as client:
        response = client.post(f"{settings_path}/certificate", json={"years": years})
    assert response.status_code == 422


def test_certificate_generation_active_pending_and_invalid_years(api_app):
    with TestClient(api_app) as client:
        active = client.post(f"{settings_path}/certificate", json={"years": 1})
        pending = client.post(f"{settings_path}/certificate", json={"years": 1})
        invalid = client.post(f"{settings_path}/certificate", json={"years": 0})
    assert active.status_code == pending.status_code == 200
    assert active.json()["certificate"] is not None and active.json()["pending_certificate"] is None
    assert pending.json()["certificate"] == active.json()["certificate"]
    assert pending.json()["pending_certificate"] is not None
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Microsoft 365: Laufzeit muss 1, 2 oder 3 Jahre sein"}


def test_certificate_write_failures_return_safe_server_error(api_app, monkeypatch):
    failure = microsoft365.Microsoft365Error("internal write failure")
    monkeypatch.setattr(microsoft365, "generate_certificate", lambda _years: (_ for _ in ()).throw(failure))
    with TestClient(api_app) as client:
        creation = client.post(f"{settings_path}/certificate", json={"years": 1})
    assert creation.status_code == 500
    assert creation.json() == {"detail": "Microsoft 365: Zertifikat konnte nicht gespeichert werden"}
    assert "internal write failure" not in creation.text

    monkeypatch.setattr(microsoft365, "activate_pending_certificate", lambda: (_ for _ in ()).throw(failure))
    with TestClient(api_app) as client:
        activation = client.post(f"{settings_path}/certificate/activate")
    assert activation.status_code == 500
    assert activation.json() == {"detail": "Microsoft 365: Zertifikat konnte nicht gespeichert werden"}
    assert "internal write failure" not in activation.text


def test_certificate_activate_success_and_conflict(api_app):
    with TestClient(api_app) as client:
        absent = client.post(f"{settings_path}/certificate/activate")
        client.post(f"{settings_path}/certificate", json={"years": 1})
        created = client.post(f"{settings_path}/certificate", json={"years": 1}).json()
        activated = client.post(f"{settings_path}/certificate/activate")
    assert absent.status_code == 409
    assert absent.json() == {"detail": "Microsoft 365: kein neues Zertifikat vorhanden"}
    assert activated.status_code == 200
    assert activated.json()["certificate"] == created["pending_certificate"]
    assert activated.json()["pending_certificate"] is None


def test_certificate_download_active_and_pending_has_safe_headers(api_app):
    with TestClient(api_app) as client:
        client.post(f"{settings_path}/certificate", json={"years": 1})
        client.post(f"{settings_path}/certificate", json={"years": 1})
        metadata = client.get(settings_path).json()
        active = client.get(f"{settings_path}/certificate")
        pending = client.get(f"{settings_path}/certificate", params={"slot": "pending"})
        invalid = client.get(f"{settings_path}/certificate", params={"slot": "x"})
    assert active.status_code == pending.status_code == 200
    assert active.headers["content-type"] == "application/x-pem-file"
    assert active.headers["cache-control"] == pending.headers["cache-control"] == "no-store"
    expiry_date = metadata["certificate"]["expires_at"][:10].replace("-", "")
    assert active.headers["content-disposition"] == f'attachment; filename="marathon-microsoft365-{expiry_date}.cer"'
    pending_expiry_date = metadata["pending_certificate"]["expires_at"][:10].replace("-", "")
    assert pending.headers["content-disposition"] == f'attachment; filename="marathon-microsoft365-{pending_expiry_date}.cer"'
    assert active.text.startswith("-----BEGIN CERTIFICATE-----")
    assert pending.text.startswith("-----BEGIN CERTIFICATE-----")
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Microsoft 365: slot muss active oder pending sein"}


def test_certificate_download_missing_returns_not_found(api_app):
    with TestClient(api_app) as client:
        responses = [
            client.get(f"{settings_path}/certificate"),
            client.get(f"{settings_path}/certificate", params={"slot": "pending"}),
        ]
    assert [response.status_code for response in responses] == [404, 404]
    assert all(response.json() == {"detail": "Microsoft 365: kein Zertifikat vorhanden"} for response in responses)


def test_certificate_delete_returns_settings_and_preserves_other_slot(api_app, db_engine):
    microsoft365.generate_certificate(1)
    microsoft365.generate_certificate(1)
    microsoft365._update_data_bounded("refresh_token", "preserved-token", 10.0)
    _configure(db_engine, "admin@example.test")
    with TestClient(api_app) as client:
        client.put(mail_path, json={"method": "microsoft365"})
        active_before = client.get(settings_path).json()["certificate"]
        pending_deleted = client.delete(f"{settings_path}/certificate", params={"slot": "pending"})
        pending_state = client.get(settings_path).json()
        microsoft365.generate_certificate(1)
        active_deleted = client.delete(f"{settings_path}/certificate")
        active_state = client.get(settings_path).json()
        notices_after_active_delete = client.get("/api/v1/notices")

    assert pending_deleted.status_code == 200
    assert pending_deleted.json() == pending_state
    assert pending_state["certificate"] == active_before
    assert pending_state["pending_certificate"] is None
    assert active_deleted.status_code == 200
    assert active_deleted.json() == active_state
    assert active_state["certificate"] is None
    assert active_state["pending_certificate"] is not None
    assert active_state["account"] == "admin@example.test"
    assert notices_after_active_delete.status_code == 200
    assert notices_after_active_delete.json() == {"mail_certificate_expires_at": None}
    assert microsoft365._read_data()["refresh_token"] == "preserved-token"


def test_certificate_delete_missing_and_invalid_slot(api_app):
    with TestClient(api_app) as client:
        missing = [
            client.delete(f"{settings_path}/certificate"),
            client.delete(f"{settings_path}/certificate", params={"slot": "pending"}),
        ]
        invalid = client.delete(f"{settings_path}/certificate", params={"slot": "x"})
    assert [response.status_code for response in missing] == [404, 404]
    assert all(response.json() == {"detail": "Microsoft 365: kein Zertifikat vorhanden"} for response in missing)
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Microsoft 365: slot muss active oder pending sein"}


def test_certificate_delete_maps_operation_errors(api_app, monkeypatch):
    with TestClient(api_app) as client:
        monkeypatch.setattr(
            microsoft365, "delete_certificate",
            lambda _slot="active": (_ for _ in ()).throw(ValueError("Microsoft 365: slot muss active oder pending sein")),
        )
        invalid = client.delete(f"{settings_path}/certificate", params={"slot": "pending"})
        monkeypatch.setattr(
            microsoft365, "delete_certificate",
            lambda _slot="active": (_ for _ in ()).throw(microsoft365.Microsoft365Error("internal write failure")),
        )
        failed = client.delete(f"{settings_path}/certificate")
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Microsoft 365: slot muss active oder pending sein"}
    assert failed.status_code == 500
    assert failed.json() == {"detail": "Microsoft 365: Zertifikat konnte nicht gelöscht werden"}
    assert "internal write failure" not in failed.text


def test_new_certificate_admin_routes_reject_regular_users(api_app):
    api_app.dependency_overrides[current_user] = lambda: AuthUser(
        "test-user", "user@test.local", "Test User", "user", "user-session"
    )
    with TestClient(api_app) as client:
        responses = [
            client.post(f"{settings_path}/certificate", json={"years": 1}),
            client.post(f"{settings_path}/certificate/activate"),
            client.get(f"{settings_path}/certificate"),
            client.delete(f"{settings_path}/certificate"),
        ]
    assert [response.status_code for response in responses] == [403, 403, 403, 403]


def test_connect_requires_certificate(api_app, db_engine):
    _configure(db_engine)
    with TestClient(api_app) as client:
        response = client.get(f"{settings_path}/connect")
    assert response.status_code == 409
    assert "Microsoft 365: Tenant-ID, Client-ID und Zertifikat zuerst einrichten" in response.text


def test_notices_requires_session_and_allows_user(api_app, db_engine, monkeypatch):
    from marathon.server.app import create_app as create_test_app

    anonymous_app = create_test_app(engine=db_engine)
    with TestClient(anonymous_app) as client:
        anonymous = client.get("/api/v1/notices")
    assert anonymous.status_code == 401
    _configure(db_engine)
    with db_engine.begin() as connection:
        from marathon.server.db.settings_writes import save_mail_method
        save_mail_method(connection, "microsoft365")
    api_app.dependency_overrides[current_user] = lambda: AuthUser(
        "test-user", "user@test.local", "Test User", "user", "user-session"
    )
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(microsoft365, "certificate_info", lambda slot="active": SimpleNamespace(
        thumbprint="fingerprint", expires_at=now + timedelta(days=30)
    ) if slot == "active" else None)
    with TestClient(api_app) as client:
        notice = client.get("/api/v1/notices")
    assert notice.status_code == 200
    assert notice.json()["mail_certificate_expires_at"] == (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("days, expected", [(31, None), (30, True), (-1, True)])
def test_notices_certificate_expiry_threshold(api_app, db_engine, monkeypatch, days, expected):
    from marathon.server.db.settings_writes import save_mail_method

    _configure(db_engine)
    with db_engine.begin() as connection:
        save_mail_method(connection, "microsoft365")
    now = datetime.now(timezone.utc)
    if days < 0:
        microsoft365.generate_certificate(1, now=now - timedelta(days=370))
        assert microsoft365.certificate_info() is not None
    else:
        monkeypatch.setattr(microsoft365, "certificate_info", lambda slot="active": SimpleNamespace(
            thumbprint="fingerprint", expires_at=now + timedelta(days=days)
        ) if slot == "active" else None)
    with TestClient(api_app) as client:
        response = client.get("/api/v1/notices")
    assert response.status_code == 200
    value = response.json()["mail_certificate_expires_at"]
    assert (value is not None) is bool(expected)


def test_notices_is_null_when_smtp_is_selected(api_app, db_engine):
    from marathon.server.db.settings_writes import save_mail_method

    microsoft365.generate_certificate(1)
    with db_engine.begin() as connection:
        save_mail_method(connection, "smtp")
    with TestClient(api_app) as client:
        response = client.get("/api/v1/notices")
    assert response.status_code == 200
    assert response.json()["mail_certificate_expires_at"] is None
