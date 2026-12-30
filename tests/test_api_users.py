"""User-management API tests backed by local PostgreSQL."""

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_test_user, sign_in
from marathon.server.app import create_app
from marathon.server.auth.names import name_error
from marathon.server.auth.sessions import cookie_name, create_session
from marathon.server.config import AuthConfig
from records import insert_records


PROTECTED_EMAIL = "protected@test.local"


@pytest.fixture
def admin_client(db_engine):
    app = create_app(engine=db_engine, auth_config=AuthConfig())
    admin = sign_in(app)
    with TestClient(app) as client:
        yield app, client, admin


def _insert_session(connection, user_id, user_agent="test-agent", device_label=""):
    token = create_session(connection, user_id, user_agent, 180, device_label)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session_id = connection.execute(
        text("SELECT id FROM sessions WHERE token_hash = :token_hash"), {"token_hash": token_hash}
    ).scalar_one()
    return session_id, token


def test_list_users_reports_active_sessions_locks_and_sorted_roles(admin_client, db_engine):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        alpha = create_test_user(connection, "alpha@test.local")
        zeta = create_test_user(connection, "zeta@test.local", "admin")
        expired = create_test_user(connection, "expired@test.local")
        _insert_session(connection, alpha.id)
        expired_session, _ = _insert_session(connection, zeta.id)
        connection.execute(text("UPDATE sessions SET expires_at = now() - interval '1 second' WHERE id = :id"), {"id": expired_session})
        connection.execute(
            text("INSERT INTO auth_locks (email, locked_until) VALUES (:email, now() + interval '1 hour')"),
            {"email": alpha.email},
        )
        connection.execute(
            text("INSERT INTO auth_locks (email, locked_until) VALUES ('expired@test.local', now() - interval '1 hour')")
        )
        connection.execute(
            text("INSERT INTO users (id, email, role) VALUES ('protected-user', :email, 'admin')"),
            {"email": PROTECTED_EMAIL},
        )

    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET display_name = CASE id "
                 "WHEN :zeta_id THEN 'Otto Name' WHEN :alpha_id THEN 'Özil Name' "
                 "WHEN :expired_id THEN 'Paul Name' ELSE '' END"),
            {"zeta_id": zeta.id, "alpha_id": alpha.id, "expired_id": expired.id},
        )
    response = client.get("/api/v1/users")

    assert response.status_code == 200
    users = response.json()
    assert [user["id"] for user in users] == [zeta.id, alpha.id, expired.id, "protected-user"]
    assert set(users[0]) == {
        "id", "email", "display_name", "role", "protected", "created_at", "last_login_at", "session_count", "locked_until"
    }
    alpha_record = next(user for user in users if user["id"] == alpha.id)
    zeta_record = next(user for user in users if user["id"] == zeta.id)
    protected_record = next(user for user in users if user["email"] == PROTECTED_EMAIL)
    expired_record = next(user for user in users if user["email"] == "expired@test.local")
    assert alpha_record["role"] == "user"
    assert alpha_record["session_count"] == 1
    assert alpha_record["locked_until"] is not None
    assert alpha_record["protected"] is False
    assert zeta_record["session_count"] == 0
    assert zeta_record["locked_until"] is None
    assert protected_record["protected"] is False
    assert expired_record["locked_until"] is None
    assert alpha_record["created_at"].endswith("+00:00")
    assert alpha_record["last_login_at"] is None

    changed = client.put(f"/api/v1/users/{alpha.id}", json={"role": "admin"})
    assert changed.status_code == 200
    assert changed.json()["role"] == "admin"
    assert client.put(f"/api/v1/users/{alpha.id}", json={"role": "other"}).status_code == 422
    missing = client.put("/api/v1/users/not-found", json={"role": "admin"})
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Nutzer nicht gefunden"}


def test_admin_can_demote_or_delete_another_admin_and_cannot_self_delete(admin_client, db_engine):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        only_admin = create_test_user(connection, "single-admin@test.local", "admin")

    demoted = client.put(f"/api/v1/users/{only_admin.id}", json={"role": "user"})
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "user"
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE users SET role = 'admin' WHERE id = :id"), {"id": only_admin.id})
    deleted = client.delete(f"/api/v1/users/{only_admin.id}")
    assert deleted.status_code == 204

    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('test-admin', 'self@test.local', '', 'admin')")
        )
    own_delete = client.delete("/api/v1/users/test-admin")
    assert own_delete.status_code == 409
    assert own_delete.json() == {"detail": "Du kannst Dein eigenes Konto nicht löschen"}


def test_delete_user_removes_sessions_and_clears_workflow_owner(admin_client, db_engine):
    _, client, _ = admin_client
    insert_records(db_engine, __import__("datetime").datetime(2025, 1, 2, tzinfo=__import__("datetime").timezone.utc))
    with db_engine.begin() as connection:
        account = create_test_user(connection, "delete@test.local")
        connection.execute(text("UPDATE workflows SET owner_user_id = :user_id WHERE id = 'wf-a'"), {"user_id": account.id})
        _insert_session(connection, account.id)
        _insert_session(connection, account.id, "second-agent")

    response = client.delete(f"/api/v1/users/{account.id}")

    assert response.status_code == 204
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM users WHERE id = :id"), {"id": account.id}).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM sessions WHERE user_id = :id"), {"id": account.id}).scalar_one() == 0
        assert connection.execute(text("SELECT owner_user_id FROM workflows WHERE id = 'wf-a'")).scalar_one() is None
    missing = client.delete(f"/api/v1/users/{account.id}")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Nutzer nicht gefunden"}


def test_session_listing_marks_real_current_cookie_and_revokes_sessions(db_engine):
    with db_engine.begin() as connection:
        admin = create_test_user(connection, "session-admin@test.local", "admin")
        target = create_test_user(connection, "session-target@test.local")
        current_id, token = _insert_session(
            connection,
            admin.id,
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        )
        other_id, _ = _insert_session(connection, admin.id, "other-browser", "Saved device")
        connection.execute(text("UPDATE sessions SET created_at = now() - interval '1 minute' WHERE id = :id"), {"id": current_id})
        first_target_id, _ = _insert_session(connection, target.id, "target-first")
        second_target_id, _ = _insert_session(connection, target.id, "target-second")
        connection.execute(text("UPDATE sessions SET created_at = now() - interval '1 minute' WHERE id = :id"), {"id": first_target_id})

    app = create_app(engine=db_engine)
    with TestClient(app, base_url="https://testserver") as client:
        response = client.get(
            f"/api/v1/users/{admin.id}/sessions",
            headers={"Cookie": f"{cookie_name}={token}"},
        )
        assert response.status_code == 200
        sessions = response.json()
        assert sessions[0]["id"] == other_id
        assert sessions[1]["id"] == current_id
        assert sessions[0]["current"] is False
        assert sessions[1]["current"] is True
        assert sessions[0]["user_agent"] == "other-browser"
        assert sessions[0]["device"] == "Saved device"
        assert sessions[1]["device"] == "Chrome · Windows"
        assert all(set(item) == {"id", "user_agent", "device", "created_at", "last_seen_at", "expires_at", "current"} for item in sessions)

        deleted = client.delete(f"/api/v1/users/{target.id}/sessions/{first_target_id}", headers={"Cookie": f"{cookie_name}={token}"})
        assert deleted.status_code == 204
        all_deleted = client.delete(f"/api/v1/users/{target.id}/sessions", headers={"Cookie": f"{cookie_name}={token}"})
        assert all_deleted.status_code == 204
        assert client.get(f"/api/v1/users/{target.id}/sessions", headers={"Cookie": f"{cookie_name}={token}"}).json() == []

        missing_session = client.delete(f"/api/v1/users/{admin.id}/sessions/not-found", headers={"Cookie": f"{cookie_name}={token}"})
        assert missing_session.status_code == 404
        assert missing_session.json() == {"detail": "Sitzung nicht gefunden"}
        missing_user = client.get("/api/v1/users/not-found/sessions", headers={"Cookie": f"{cookie_name}={token}"})
        assert missing_user.status_code == 404
        assert missing_user.json() == {"detail": "Nutzer nicht gefunden"}
        own_deleted = client.delete(f"/api/v1/users/{admin.id}/sessions/{current_id}", headers={"Cookie": f"{cookie_name}={token}"})
        assert own_deleted.status_code == 204


def test_unlock_and_directory_for_signed_in_user(admin_client, db_engine):
    app, client, _ = admin_client
    with db_engine.begin() as connection:
        locked = create_test_user(connection, "locked@test.local")
        z_directory = create_test_user(connection, "z-directory@test.local")
        a_directory = create_test_user(connection, "a-directory@test.local")
        connection.execute(
            text("UPDATE users SET display_name = CASE id WHEN :z_id THEN 'Özil Name' "
                 "WHEN :a_id THEN 'Otto Name' ELSE display_name END"),
            {"z_id": z_directory.id, "a_id": a_directory.id},
        )
        connection.execute(
            text("INSERT INTO auth_locks (email, locked_until) VALUES (:email, now() + interval '1 hour')"),
            {"email": locked.email},
        )
        connection.execute(text("INSERT INTO auth_failures (email) VALUES (:email)"), {"email": locked.email})

    assert client.delete(f"/api/v1/users/{locked.id}/lock").status_code == 204
    assert client.delete(f"/api/v1/users/{locked.id}/lock").status_code == 204
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM auth_locks WHERE email = :email"), {"email": locked.email}).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM auth_failures WHERE email = :email"), {"email": locked.email}).scalar_one() == 0
    assert client.delete("/api/v1/users/missing/lock").json() == {"detail": "Nutzer nicht gefunden"}

    user = create_test_user_for_directory(db_engine)
    sign_in(app, user)
    directory = client.get("/api/v1/users/directory")
    assert directory.status_code == 200
    ordered = directory.json()
    assert [entry["id"] for entry in ordered[:2]] == [a_directory.id, z_directory.id]
    assert [entry["email"] for entry in ordered[2:]] == sorted(entry["email"] for entry in ordered[2:])
    assert all(set(entry) == {"id", "email", "display_name"} for entry in directory.json())


def create_test_user_for_directory(db_engine):
    with db_engine.begin() as connection:
        return create_test_user(connection, "directory-user@test.local")


def test_emergency_account_is_protected(admin_client, db_engine):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Notfallzugang', 'admin')")
        )
        ordinary = create_test_user(connection, "ordinary@test.local")

    users_response = client.get("/api/v1/users")

    assert users_response.status_code == 200
    users = users_response.json()
    emergency = next(user for user in users if user["id"] == "emergency")
    assert emergency["email"] == ""
    assert emergency["display_name"] == "Notfallzugang"
    assert emergency["role"] == "admin"
    assert emergency["protected"] is True
    assert all(user["protected"] is False for user in users if user["id"] != "emergency")

    changed = client.put("/api/v1/users/emergency", json={"role": "user"})
    assert changed.status_code == 409
    assert changed.json() == {"detail": "Beim Konto „Server“ lässt sich nur die E-Mail-Adresse ändern"}
    deleted = client.delete("/api/v1/users/emergency")
    assert deleted.status_code == 409
    assert deleted.json() == {"detail": "Das Konto „Server“ lässt sich nicht löschen"}
    assert any(user["id"] == ordinary.id for user in users)


def test_emergency_admin_counts_as_admin(admin_client, db_engine):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        only_real_admin = create_test_user(connection, "real-admin@test.local", "admin")
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Server', 'admin')")
        )

    accepted_demotion = client.put(f"/api/v1/users/{only_real_admin.id}", json={"role": "user"})
    assert accepted_demotion.status_code == 200
    assert accepted_demotion.json()["role"] == "user"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE users SET role = 'admin' WHERE id = :id"), {"id": only_real_admin.id})

    accepted_delete = client.delete(f"/api/v1/users/{only_real_admin.id}")
    assert accepted_delete.status_code == 204


def test_directory_excludes_emergency_account(admin_client, db_engine):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Notfallzugang', 'admin')")
        )
        ordinary = create_test_user(connection, "directory-visible@test.local")

    response = client.get("/api/v1/users/directory")

    assert response.status_code == 200
    assert all(entry["id"] != "emergency" for entry in response.json())
    assert any(entry["id"] == ordinary.id for entry in response.json())


def test_emergency_lock_can_be_lifted(admin_client, db_engine):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Notfallzugang', 'admin')")
        )
        connection.execute(
            text("INSERT INTO auth_locks (email, locked_until) VALUES ('', now() + interval '1 hour')")
        )
        connection.execute(text("INSERT INTO auth_failures (email) VALUES ('')"))

    response = client.delete("/api/v1/users/emergency/lock")

    assert response.status_code == 204
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM auth_locks WHERE email = ''")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM auth_failures WHERE email = ''")).scalar_one() == 0




def _set_allowed_domains(db_engine, domains):
    import json

    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('auth.allowed_domains', CAST(:domains AS jsonb)) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"),
            {"domains": json.dumps(domains)},
        )


def test_admin_updates_name_email_and_role_and_allows_unchanged_email_domain(db_engine, admin_client):
    _, client, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        target = create_test_user(connection, "target@test.local")

    changed = client.put(
        f"/api/v1/users/{target.id}",
        json={"name": " Hans-Peter   Müller ", "email": "New@allowed.local", "role": "admin"},
    )
    assert changed.status_code == 200
    assert changed.json()["email"] == "new@allowed.local"
    assert changed.json()["display_name"] == "Hans-Peter Müller"
    assert changed.json()["role"] == "admin"

    _set_allowed_domains(db_engine, [])
    unchanged_email = client.put(f"/api/v1/users/{target.id}", json={"email": "NEW@ALLOWED.LOCAL"})
    assert unchanged_email.status_code == 200
    assert unchanged_email.json()["email"] == "new@allowed.local"


def test_admin_user_update_validation_and_failures_are_atomic(db_engine, admin_client):
    _, client, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        target = create_test_user(connection, "target@test.local")
        existing = create_test_user(connection, "existing@allowed.local")

    duplicate = client.put(
        f"/api/v1/users/{target.id}",
        json={"name": "Alex Beispiel", "email": existing.email, "role": "admin"},
    )
    foreign_domain = client.put(
        f"/api/v1/users/{target.id}",
        json={"name": "Alex Beispiel", "email": "person@foreign.local", "role": "admin"},
    )
    invalid_name = client.put(f"/api/v1/users/{target.id}", json={"name": "Alex von Beispiel", "role": "admin"})
    invalid_email = client.put(f"/api/v1/users/{target.id}", json={"email": "not-an-email"})

    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Diese E-Mail-Adresse gehört schon zu einem Konto"}
    assert foreign_domain.status_code == 422
    assert foreign_domain.json() == {
        "detail": "E-Mail-Adresse: Domain ist nicht freigegeben (Einstellungen → Anmeldung)"
    }
    assert invalid_name.status_code == 422
    assert invalid_name.json() == {"detail": name_error}
    assert invalid_email.status_code == 422
    assert invalid_email.json() == {"detail": "Bitte eine gültige E-Mail-Adresse eingeben"}
    with db_engine.connect() as connection:
        current = connection.execute(
            text("SELECT email, display_name, role FROM users WHERE id = :id"), {"id": target.id}
        ).mappings().one()
    assert dict(current) == {"email": target.email, "display_name": "", "role": "user"}


@pytest.mark.parametrize("payload", [{}, {"name": None}, {"email": None, "role": None}])
def test_admin_user_update_requires_a_non_null_change(admin_client, payload):
    _, client, _ = admin_client
    response = client.put("/api/v1/users/not-found", json=payload)
    assert response.status_code == 422
    assert response.json() == {"detail": "Keine Änderung angegeben"}


def test_server_email_only_and_test_dummy_protection(db_engine, admin_client):
    _, client, _ = admin_client
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES "
                 "('emergency', '', 'Server', 'admin'), ('test-dummy', 'test-dummy@marathon.local', 'Test-Dummy', 'user')")
        )

    server = client.put("/api/v1/users/emergency", json={"name": "Alex Beispiel"})
    deleted_server = client.delete("/api/v1/users/emergency")
    dummy_name = client.put("/api/v1/users/test-dummy", json={"name": "Alex Beispiel"})
    dummy_email = client.put("/api/v1/users/test-dummy", json={"email": "new@test.local"})
    dummy_role = client.put("/api/v1/users/test-dummy", json={"role": "admin"})

    assert server.status_code == 409
    assert server.json() == {"detail": "Beim Konto „Server“ lässt sich nur die E-Mail-Adresse ändern"}
    assert deleted_server.status_code == 409
    assert deleted_server.json() == {"detail": "Das Konto „Server“ lässt sich nicht löschen"}
    assert dummy_name.status_code == dummy_email.status_code == 409
    assert dummy_name.json() == dummy_email.json() == {
        "detail": "Das Konto „Test-Dummy“ lässt sich nicht ändern"
    }
    assert dummy_role.status_code == 200
    assert dummy_role.json()["role"] == "admin"


def test_email_change_invalidates_old_code_but_keeps_existing_session(db_engine, admin_client):
    from marathon.server.auth.codes import hash_code

    _, admin, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        target = create_test_user(connection, "old@allowed.local")
        session_id, token = _insert_session(connection, target.id)
        connection.execute(
            text("INSERT INTO auth_codes (id, email, code_hash, expires_at) "
                 "VALUES ('old-code', :email, :code_hash, now() + interval '10 minutes')"),
            {"email": target.email, "code_hash": hash_code(target.email, "123456")},
        )

    changed = admin.put(f"/api/v1/users/{target.id}", json={"email": "new@allowed.local"})
    assert changed.status_code == 200
    with db_engine.connect() as connection:
        consumed = connection.execute(
            text("SELECT consumed_at IS NOT NULL FROM auth_codes WHERE id = 'old-code'")
        ).scalar_one()
        saved_session = connection.execute(
            text("SELECT count(*) FROM sessions WHERE id = :id AND user_id = :user_id"),
            {"id": session_id, "user_id": target.id},
        ).scalar_one()
    assert consumed is True
    assert saved_session == 1

    app = create_app(engine=db_engine, auth_config=AuthConfig())
    with TestClient(app, base_url="https://testserver") as client:
        cookie = {"Cookie": f"{cookie_name}={token}"}
        current = client.get("/api/v1/auth/me", headers=cookie)
        old_code = client.post("/api/v1/auth/confirm", json={"email": target.email, "code": "123456"})
    assert current.status_code == 200
    assert current.json()["email"] == "new@allowed.local"
    assert old_code.status_code == 400
    assert old_code.json() == {"detail": "Code ungültig oder abgelaufen"}



def _set_server_email(db_engine, email):
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('auth.server_email', CAST(:value AS jsonb)) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"),
            {"value": json.dumps(email)},
        )


def test_admin_cannot_demote_self_with_other_changes(admin_client, db_engine):
    _, client, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) "
                 "VALUES ('test-admin', 'self@allowed.local', 'Original Name', 'admin')")
        )

    response = client.put(
        "/api/v1/users/test-admin",
        json={"role": "user", "name": "Changed Name", "email": "changed@allowed.local"},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Deine eigene Admin-Rolle kann nur ein anderer Admin oder das Konto „Server“ ändern"
    }
    with db_engine.connect() as connection:
        saved = connection.execute(
            text("SELECT email, display_name, role FROM users WHERE id = 'test-admin'")
        ).mappings().one()
    assert dict(saved) == {"email": "self@allowed.local", "display_name": "Original Name", "role": "admin"}


def test_server_email_normalizes_validates_clears_and_may_match_an_account(admin_client, db_engine):
    _, client, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Server', 'admin')")
        )
        duplicate = create_test_user(connection, "duplicate@allowed.local")

    changed = client.put("/api/v1/users/emergency", json={"email": "  SUPPORT@Allowed.Local  "})
    assert changed.status_code == 200
    assert changed.json()["email"] == "support@allowed.local"
    assert next(user for user in client.get("/api/v1/users").json() if user["id"] == "emergency")["email"] == "support@allowed.local"

    _set_allowed_domains(db_engine, [])
    unchanged = client.put("/api/v1/users/emergency", json={"email": " SUPPORT@Allowed.Local "})
    assert unchanged.status_code == 200
    assert unchanged.json()["email"] == "support@allowed.local"
    invalid = client.put("/api/v1/users/emergency", json={"email": "not-an-email"})
    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Bitte eine gültige E-Mail-Adresse eingeben"}

    _set_allowed_domains(db_engine, ["allowed.local"])
    duplicate_address = client.put("/api/v1/users/emergency", json={"email": duplicate.email})
    assert duplicate_address.status_code == 200
    assert duplicate_address.json()["email"] == duplicate.email

    rejected = client.put("/api/v1/users/emergency", json={"email": "person@foreign.local"})
    assert rejected.status_code == 422
    assert rejected.json() == {
        "detail": "E-Mail-Adresse: Domain ist nicht freigegeben (Einstellungen → Anmeldung)"
    }
    assert next(user for user in client.get("/api/v1/users").json() if user["id"] == "emergency")["email"] == duplicate.email

    cleared = client.put("/api/v1/users/emergency", json={"email": " 	 "})
    assert cleared.status_code == 200
    assert cleared.json()["email"] == ""
    with db_engine.connect() as connection:
        stored_user_email = connection.execute(text("SELECT email FROM users WHERE id = 'emergency'")).scalar_one()
        stored_setting = connection.execute(
            text("SELECT value FROM settings WHERE key = 'auth.server_email'")
        ).scalar_one()
    assert stored_user_email == ""
    assert stored_setting == ""


def test_server_rejects_role_or_name_without_changing_email(admin_client, db_engine):
    _, client, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Server', 'admin')")
        )
    _set_server_email(db_engine, "before@allowed.local")

    for payload in (
        {"role": "user"},
        {"name": "Changed Name"},
        {"email": "after@allowed.local", "role": "user"},
        {"email": "after@allowed.local", "name": "Changed Name"},
    ):
        response = client.put("/api/v1/users/emergency", json=payload)
        assert response.status_code == 409
        assert response.json() == {"detail": "Beim Konto „Server“ lässt sich nur die E-Mail-Adresse ändern"}
        server = next(user for user in client.get("/api/v1/users").json() if user["id"] == "emergency")
        assert server["email"] == "before@allowed.local"
        assert server["display_name"] == "Server"
        assert server["role"] == "admin"


def test_missing_server_account_stays_not_found(admin_client):
    _, client, _ = admin_client
    response = client.put("/api/v1/users/emergency", json={"role": "user"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Nutzer nicht gefunden"}


def test_server_email_does_not_change_email_code_login_identity(admin_client, db_engine):
    from marathon.server.auth.codes import hash_code

    _, client, _ = admin_client
    _set_allowed_domains(db_engine, ["allowed.local"])
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Server', 'admin')")
        )
        account = create_test_user(connection, "login@allowed.local")
    saved = client.put("/api/v1/users/emergency", json={"email": account.email})
    assert saved.status_code == 200
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO auth_codes (id, email, code_hash, expires_at) "
                 "VALUES ('server-address-code', :email, :code_hash, now() + interval '10 minutes')"),
            {"email": account.email, "code_hash": hash_code(account.email, "123456")},
        )

    login = client.post("/api/v1/auth/confirm", json={"email": account.email, "code": "123456"})

    assert login.status_code == 200
    assert login.json()["id"] == account.id
    with db_engine.connect() as connection:
        emergency_email = connection.execute(text("SELECT email FROM users WHERE id = 'emergency'")).scalar_one()
    assert emergency_email == ""


def test_bug_report_recipients_deduplicate_sort_and_exclude_special_accounts(db_engine):
    from marathon.server.db.user_writes import bug_report_recipients

    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES "
                 "('emergency', '', 'Server', 'admin'), "
                 "('test-dummy', 'test-dummy@marathon.local', 'Test-Dummy', 'admin'), "
                 "('admin-z', 'zeta@test.local', '', 'admin'), "
                 "('admin-a', 'alpha@test.local', '', 'admin'), "
                 "('ordinary', 'user@test.local', '', 'user')")
        )
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('auth.server_email', CAST(:value AS jsonb))"),
            {"value": json.dumps("alpha@test.local")},
        )
        recipients = bug_report_recipients(connection)

    assert recipients == ["alpha@test.local", "zeta@test.local"]


def test_bug_report_recipients_without_admins_returns_server_or_empty(db_engine):
    from marathon.server.db.user_writes import bug_report_recipients

    with db_engine.begin() as connection:
        server_only = bug_report_recipients(connection)
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('auth.server_email', CAST(:value AS jsonb))"),
            {"value": json.dumps("server@test.local")},
        )
        configured = bug_report_recipients(connection)
        connection.execute(text("UPDATE settings SET value = '[]'::jsonb WHERE key = 'auth.server_email'"))
        non_text = bug_report_recipients(connection)

    assert server_only == []
    assert configured == ["server@test.local"]
    assert non_text == []


def test_server_remains_last_admin_when_another_admin_is_demoted_and_deleted(admin_client, db_engine):
    _, client, signed_in_admin = admin_client
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, email, display_name, role) VALUES ('emergency', '', 'Server', 'admin')")
        )
        other_admin = create_test_user(connection, "last-admin@test.local", "admin")
        other_admin_count = connection.execute(
            text("SELECT count(*) FROM users WHERE role = 'admin' AND id NOT IN (:admin_id, 'emergency')"),
            {"admin_id": signed_in_admin.id},
        ).scalar_one()
    assert other_admin_count == 1

    demoted = client.put(f"/api/v1/users/{other_admin.id}", json={"role": "user"})
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "user"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE users SET role = 'admin' WHERE id = :id"), {"id": other_admin.id})
    deleted = client.delete(f"/api/v1/users/{other_admin.id}")
    assert deleted.status_code == 204

    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT role FROM users WHERE id = 'emergency'")
        ).scalar_one() == "admin"
        assert connection.execute(
            text("SELECT EXISTS (SELECT 1 FROM users WHERE id = :id)"), {"id": other_admin.id}
        ).scalar_one() is False
