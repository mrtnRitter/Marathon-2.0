"""Invitation API tests backed by local PostgreSQL."""

import json
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import create_test_user, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.codes import emergency_user_id
from marathon.server.auth.sessions import AuthUser
from marathon.server.config import AuthConfig
from marathon.server.mail import MailSender
from marathon.server.db.settings_writes import save_smtp_config


class FakeMailSender:
    def __init__(self, engine):
        self.engine = engine
        self.submissions = []

    def submit(self, settings, to_address, content):
        assert self.engine.pool.checkedout() == 0
        self.submissions.append((settings, to_address, content))

    def close(self):
        pass


@pytest.fixture
def invitation_client(db_engine, tmp_path):
    sender = FakeMailSender(db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('auth.allowed_domains', CAST(:value AS jsonb))"),
            {"value": json.dumps(["example.com"])},
        )
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('proxy.public_url', CAST(:value AS jsonb))"),
            {"value": json.dumps("https://invite.example.test")},
        )
        save_smtp_config(
            connection,
            host="smtp.test",
            port=587,
            username="",
            encryption="none",
            from_address="sender@example.com",
            from_name="Marathon",
        )

    app = create_app(engine=db_engine, auth_config=AuthConfig(), mail_sender=sender)
    admin = sign_in(app)
    with TestClient(app, base_url="https://testserver") as client:
        yield app, client, sender, admin


def _user_count(engine):
    with engine.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM users")).scalar_one()


def test_invitation_normalizes_deduplicates_and_uses_saved_link(invitation_client, db_engine):
    _, client, sender, _ = invitation_client
    users_before = _user_count(db_engine)

    response = client.post(
        "/api/v1/users/invitations",
        json={"emails": "A+Tag@example.com; b@example.com,\nA+Tag@EXAMPLE.COM"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "invited": ["a+tag@example.com", "b@example.com"],
        "existing": [],
    }
    assert [item[1] for item in sender.submissions] == ["a+tag@example.com", "b@example.com"]
    first = sender.submissions[0][2]
    assert first.subject == "Test Admin hat Dich zu Marathon eingeladen"
    assert "https://invite.example.test/login?email=a%2Btag%40example.com" in first.text
    assert _user_count(db_engine) == users_before


def test_existing_addresses_are_reported_and_only_existing_sends_nothing(invitation_client, db_engine):
    _, client, sender, _ = invitation_client
    with db_engine.begin() as connection:
        existing = create_test_user(connection, "known@example.com")

    response = client.post(
        "/api/v1/users/invitations",
        json={"emails": "KNOWN@Example.com; new@example.com"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "invited": ["new@example.com"],
        "existing": ["known@example.com"],
    }
    assert [item[1] for item in sender.submissions] == ["new@example.com"]

    only_existing = client.post(
        "/api/v1/users/invitations",
        json={"emails": f"{existing.email}; KNOWN@example.com"},
    )
    assert only_existing.status_code == 200
    assert only_existing.json() == {"invited": [], "existing": ["known@example.com"]}
    assert [item[1] for item in sender.submissions] == ["new@example.com"]


def test_server_invitation_has_no_inviter_name(invitation_client):
    app, client, sender, _ = invitation_client
    app.dependency_overrides[current_user] = lambda: AuthUser(
        emergency_user_id, "", "Server", "admin", "server-session"
    )

    response = client.post("/api/v1/users/invitations", json={"emails": "person@example.com"})

    assert response.status_code == 200
    assert sender.submissions[0][2].subject == "Du wurdest zu Marathon eingeladen"


def test_invitation_validation_errors_send_nothing(invitation_client, db_engine):
    _, client, sender, _ = invitation_client

    cases = [
        ("", 422, "Einladen: mindestens eine Adresse eintragen"),
        (
            ",".join(f"person{index}@example.com" for index in range(51)),
            422,
            "Einladen: höchstens 50 Adressen auf einmal",
        ),
        (
            "okay@example.com, Bad, other@",
            422,
            "Einladen: ungültige Adresse Bad, other@",
        ),
        (
            "outside@elsewhere.test",
            422,
            "Einladen: Domain nicht freigegeben bei outside@elsewhere.test",
        ),
    ]
    for emails, status_code, detail in cases:
        response = client.post("/api/v1/users/invitations", json={"emails": emails})
        assert response.status_code == status_code
        assert response.json() == {"detail": detail}
        assert sender.submissions == []

    with db_engine.begin() as connection:
        save_smtp_config(
            connection,
            host="",
            port=587,
            username="",
            encryption="none",
            from_address="",
            from_name="Marathon",
        )
    unconfigured = client.post(
        "/api/v1/users/invitations", json={"emails": "ready@example.com"}
    )
    assert unconfigured.status_code == 409
    assert unconfigured.json() == {
        "detail": "Mailversand ist nicht eingerichtet (Einstellungen → Mailversand)"
    }
    assert sender.submissions == []


def test_fifty_invites_are_allowed_but_fifty_one_are_rejected(invitation_client):
    _, client, sender, _ = invitation_client
    fifty = ",".join(f"person{index}@example.com" for index in range(50))

    accepted = client.post("/api/v1/users/invitations", json={"emails": fifty})
    assert accepted.status_code == 200
    assert len(accepted.json()["invited"]) == 50
    assert len(sender.submissions) == 50

    rejected = client.post(
        "/api/v1/users/invitations",
        json={"emails": f"{fifty},person50@example.com"},
    )
    assert rejected.status_code == 422
    assert rejected.json() == {"detail": "Einladen: höchstens 50 Adressen auf einmal"}
    assert len(sender.submissions) == 50


def test_invitations_require_admin_and_session(invitation_client, db_engine):
    app, client, _, _ = invitation_client
    app.dependency_overrides[current_user] = lambda: AuthUser(
        "ordinary", "ordinary@example.com", "Ordinary User", "user", "user-session"
    )
    forbidden = client.post(
        "/api/v1/users/invitations", json={"emails": "person@example.com"}
    )
    assert forbidden.status_code == 403
    assert forbidden.json() == {"detail": "Nur für Admins"}

    unauthenticated_app = create_app(engine=db_engine, auth_config=AuthConfig())
    with TestClient(unauthenticated_app, base_url="https://testserver") as unauthenticated_client:
        unauthorized = unauthenticated_client.post(
            "/api/v1/users/invitations", json={"emails": "person@example.com"}
        )
    assert unauthorized.status_code == 401
    assert unauthorized.json() == {"detail": "Nicht angemeldet"}



def test_invitation_response_does_not_wait_for_delivery(invitation_client, db_engine):
    app, client, _, _ = invitation_client
    delivery_started = threading.Event()
    delivery_release = threading.Event()
    database_open_during_delivery = threading.Event()

    def blocked_delivery(settings, to_address, content):
        if db_engine.pool.checkedout():
            database_open_during_delivery.set()
        delivery_started.set()
        delivery_release.wait(timeout=5)

    sender = MailSender(max_workers=1, send=blocked_delivery)
    app.state.mail_sender = sender
    outcomes = []

    def request_invitation():
        try:
            outcomes.append(
                client.post(
                    "/api/v1/users/invitations", json={"emails": "person@example.com"}
                )
            )
        except Exception as error:
            outcomes.append(error)

    request_thread = threading.Thread(target=request_invitation, daemon=True)
    request_thread.start()
    try:
        assert delivery_started.wait(timeout=1)
        request_thread.join(timeout=1)
        assert not request_thread.is_alive()
        assert len(outcomes) == 1
        assert outcomes[0].status_code == 200
        assert not delivery_release.is_set()
        assert not database_open_during_delivery.is_set()
    finally:
        delivery_release.set()
        request_thread.join(timeout=1)
        sender.close()
