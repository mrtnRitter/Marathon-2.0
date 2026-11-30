import re

from fastapi.testclient import TestClient
from sqlalchemy import text

import marathon.server.auth.codes as auth_codes
from marathon.server.app import create_app
from marathon.server.auth.codes import confirm_admin_code, create_admin_code, emergency_key, invalid_code_text
from marathon.server.auth.sessions import cookie_name
from marathon.server.auth.__main__ import main
from marathon.server.config import AuthConfig


def test_create_test_dummy_code_creates_one_fixed_user_and_preserves_role(db_engine):
    assert auth_codes.test_dummy_user_id == "test-dummy"
    assert auth_codes.test_dummy_email == "test-dummy@marathon.local"
    assert auth_codes.test_dummy_display_name == "Test-Dummy"
    assert auth_codes.test_dummy_key == "test-dummy"

    with db_engine.begin() as connection:
        auth_codes.create_test_dummy_code(connection, AuthConfig())
        user = connection.execute(
            text("SELECT id, email, display_name, role FROM users WHERE email = :email"),
            {"email": "test-dummy@marathon.local"},
        ).mappings().one()
        assert dict(user) == {
            "id": "test-dummy",
            "email": "test-dummy@marathon.local",
            "display_name": "Test-Dummy",
            "role": "user",
        }

        connection.execute(text("UPDATE users SET role = 'admin' WHERE id = 'test-dummy'"))
        auth_codes.create_test_dummy_code(connection, AuthConfig())
        users = connection.execute(
            text("SELECT id, email, display_name, role FROM users WHERE email = :email"),
            {"email": "test-dummy@marathon.local"},
        ).mappings().all()

    assert len(users) == 1
    assert users[0]["id"] == "test-dummy"
    assert users[0]["role"] == "admin"


def test_dummy_admin_code_login_sets_cookie_and_is_one_time(db_engine, tmp_path):
    with db_engine.begin() as connection:
        code = auth_codes.create_test_dummy_code(connection, AuthConfig())

    app = create_app(static_dir=tmp_path, engine=db_engine)
    with TestClient(app, base_url="https://testserver") as client:
        response = client.post("/api/v1/auth/admin-code", json={"code": code})
        repeated = client.post("/api/v1/auth/admin-code", json={"code": code})

    assert response.status_code == 200
    assert response.json() == {
        "id": "test-dummy",
        "email": "test-dummy@marathon.local",
        "display_name": "Test-Dummy",
        "role": "user",
    }
    assert cookie_name.casefold() in response.headers["set-cookie"].casefold()
    assert repeated.status_code == 400


def test_admin_and_dummy_codes_authenticate_only_their_own_accounts(db_engine):
    with db_engine.begin() as connection:
        dummy_code = auth_codes.create_test_dummy_code(connection, AuthConfig())
        admin_code = create_admin_code(connection, AuthConfig())
        dummy_outcome = confirm_admin_code(connection, dummy_code, AuthConfig())
        admin_outcome = confirm_admin_code(connection, admin_code, AuthConfig())

    assert dummy_outcome.status_code == 200
    assert dummy_outcome.user["id"] == "test-dummy"
    assert dummy_outcome.user["email"] == "test-dummy@marathon.local"
    assert admin_outcome.status_code == 200
    assert admin_outcome.user["id"] == "emergency"
    assert admin_outcome.user["email"] == ""
    assert admin_outcome.user["role"] == "admin"


def test_dummy_code_is_rejected_by_normal_email_login(db_engine, tmp_path):
    with db_engine.begin() as connection:
        code = auth_codes.create_test_dummy_code(connection, AuthConfig())

    app = create_app(static_dir=tmp_path, engine=db_engine)
    with TestClient(app, base_url="https://testserver") as client:
        response = client.post(
            "/api/v1/auth/confirm",
            json={"email": "test-dummy@marathon.local", "code": code},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": invalid_code_text}
    assert "set-cookie" not in response.headers


def test_dummy_account_is_recreated_when_missing_at_login(db_engine, tmp_path):
    with db_engine.begin() as connection:
        code = auth_codes.create_test_dummy_code(connection, AuthConfig())
        connection.execute(text("DELETE FROM users WHERE id = 'test-dummy'"))

    app = create_app(static_dir=tmp_path, engine=db_engine)
    with TestClient(app, base_url="https://testserver") as client:
        response = client.post("/api/v1/auth/admin-code", json={"code": code})

    assert response.status_code == 200
    assert response.json()["id"] == "test-dummy"
    assert response.json()["email"] == "test-dummy@marathon.local"
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM users WHERE id = 'test-dummy'")
        ).scalar_one() == 1


def test_failed_admin_code_records_one_emergency_failure(db_engine):
    with db_engine.begin() as connection:
        outcome = confirm_admin_code(connection, "not-a-code", AuthConfig())
        failures = connection.execute(
            text("SELECT count(*) FROM auth_failures WHERE email = :email"),
            {"email": emergency_key},
        ).scalar_one()

    assert outcome.status_code == 400
    assert failures == 1


def test_admin_and_dummy_codes_do_not_collide(db_engine, monkeypatch):
    generated = iter([123456, 123456, 654321])
    monkeypatch.setattr(auth_codes.secrets, "randbelow", lambda _limit: next(generated))

    with db_engine.begin() as connection:
        admin_code = create_admin_code(connection, AuthConfig())
        dummy_code = auth_codes.create_test_dummy_code(connection, AuthConfig())
        dummy_outcome = confirm_admin_code(connection, dummy_code, AuthConfig())
        admin_outcome = confirm_admin_code(connection, admin_code, AuthConfig())

    assert admin_code == "123456"
    assert dummy_code == "654321"
    assert dummy_outcome.user["id"] == "test-dummy"
    assert admin_outcome.user["id"] == "emergency"


def test_dummy_code_login_succeeds_when_emergency_account_was_locked(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO auth_locks (email, locked_until) VALUES (:email, now() + interval '1 hour')"
        ), {"email": emergency_key})
        connection.execute(text("INSERT INTO auth_failures (email) VALUES (:email)"), {"email": emergency_key})
        code = auth_codes.create_test_dummy_code(connection, AuthConfig())
        outcome = confirm_admin_code(connection, code, AuthConfig())

    assert outcome.status_code == 200
    assert outcome.user["id"] == "test-dummy"
    assert outcome.user["email"] == "test-dummy@marathon.local"


def test_test_dummy_code_cli_prints_login_instructions(tmp_path, db_engine, capsys):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text("", encoding="utf-8")

    assert main(["test-dummy-code"], config_file=config_file, engine=db_engine) == 0
    output = capsys.readouterr().out
    assert re.fullmatch(
        r"Test-Dummy-Code: \d{6} \(gültig 15 Minuten\) – auf der Anmeldeseite unter „Mit Admin-Code anmelden“ eingeben\n",
        output,
    )
