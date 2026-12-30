"""Bug-report API tests backed by local PostgreSQL."""

import logging

import pytest
from fastapi.testclient import TestClient

from auth_helpers import create_test_user, sign_in
from marathon.server.api.deps import current_user
from marathon.server.app import create_app
from marathon.server.auth.codes import emergency_user_id
from marathon.server.auth.sessions import AuthUser
from marathon.server.config import AuthConfig
from marathon.server.db.settings_writes import save_smtp_config
from marathon.server.db.user_writes import set_server_email
from marathon.server.mail import MailError


_NO_RECIPIENT_DETAIL = (
    "Der Bug-Report kann nicht gesendet werden, weil kein Empfänger hinterlegt ist. "
    "Nötig ist mindestens ein Admin oder eine E-Mail-Adresse beim Konto „Server“ (Seite „Nutzer“)."
)
_NO_MAIL_DETAIL = (
    "Der Bug-Report kann nicht gesendet werden, weil der Mailversand nicht eingerichtet ist. "
    "Bitte wende Dich an Deinen Administrator."
)


@pytest.fixture
def bug_report_client(db_engine):
    with db_engine.begin() as connection:
        save_smtp_config(
            connection,
            host="smtp.test",
            port=587,
            username="",
            encryption="none",
            from_address="sender@example.com",
            from_name="Marathon",
        )

    app = create_app(engine=db_engine)
    signed_in = AuthUser(
        "reporter", "reporter@example.com", "Report User", "user", "report-session"
    )
    sign_in(app, signed_in)
    with TestClient(app, base_url="https://testserver") as client:
        yield app, client, signed_in


def _payload(**overrides):
    payload = {
        "subject": "Anfrage hängt",
        "goal": "Film öffnen",
        "expected": "Die Seite öffnet sich",
        "actual": "Die Seite bleibt leer",
    }
    payload.update(overrides)
    return payload


def test_regular_user_sends_to_deduplicated_admins_and_server_with_sender(
    bug_report_client, db_engine, monkeypatch
):
    _, client, signed_in = bug_report_client
    with db_engine.begin() as connection:
        create_test_user(connection, "admin-a@example.com", "admin")
        create_test_user(connection, "admin-b@example.com", "admin")
        set_server_email(connection, "admin-a@example.com")

    submissions = []

    def deliver(settings, recipients, content):
        assert db_engine.pool.checkedout() == 0
        submissions.append((settings, recipients, content))

    from marathon.server import mail

    monkeypatch.setattr(mail, "deliver_mail", deliver)
    status = client.get("/api/v1/bug-reports/status")
    assert status.status_code == 200
    assert status.json() == {"available": True, "detail": None}
    assert "admin-a@example.com" not in status.text

    response = client.post(
        "/api/v1/bug-reports",
        json=_payload(goal="  Film öffnen\nmit Ton  ", expected="  Vollbild\n  ", actual=" Fehler "),
    )

    assert response.status_code == 200
    assert response.json() == {"detail": "Bug-Report gesendet"}
    assert len(submissions) == 1
    _, recipients, content = submissions[0]
    assert recipients == ["admin-a@example.com", "admin-b@example.com"]
    assert f"Von: {signed_in.display_name} <{signed_in.email}>" in content.text
    assert "Was wolltest Du machen?\nFilm öffnen\nmit Ton" in content.text
    assert "Was hast Du erwartet?\nVollbild" in content.text
    assert "Was ist passiert?\nFehler" in content.text


def test_server_email_is_the_only_recipient(bug_report_client, db_engine, monkeypatch):
    _, client, _ = bug_report_client
    with db_engine.begin() as connection:
        set_server_email(connection, "server@example.com")

    submissions = []
    from marathon.server import mail

    monkeypatch.setattr(
        mail, "deliver_mail", lambda settings, recipients, content: submissions.append(recipients)
    )

    response = client.post("/api/v1/bug-reports", json=_payload())

    assert response.status_code == 200
    assert submissions == [["server@example.com"]]


def test_no_recipient_is_reported_by_status_and_post(bug_report_client, monkeypatch):
    _, client, _ = bug_report_client
    called = False

    def deliver(*args):
        nonlocal called
        called = True

    from marathon.server import mail

    monkeypatch.setattr(mail, "deliver_mail", deliver)
    status = client.get("/api/v1/bug-reports/status")
    response = client.post("/api/v1/bug-reports", json=_payload())

    assert status.status_code == 200
    assert status.json() == {"available": False, "detail": _NO_RECIPIENT_DETAIL}
    assert response.status_code == 409
    assert response.json() == {"detail": _NO_RECIPIENT_DETAIL}
    assert not called


def test_unconfigured_mail_is_reported_by_status_and_post(bug_report_client, db_engine, monkeypatch):
    _, client, _ = bug_report_client
    with db_engine.begin() as connection:
        create_test_user(connection, "admin@example.com", "admin")
        save_smtp_config(
            connection,
            host="",
            port=587,
            username="",
            encryption="none",
            from_address="",
            from_name="Marathon",
        )

    called = False

    def deliver(*args):
        nonlocal called
        called = True

    from marathon.server import mail

    monkeypatch.setattr(mail, "deliver_mail", deliver)
    status = client.get("/api/v1/bug-reports/status")
    response = client.post("/api/v1/bug-reports", json=_payload())

    assert status.status_code == 200
    assert status.json() == {"available": False, "detail": _NO_MAIL_DETAIL}
    assert response.status_code == 409
    assert response.json() == {"detail": _NO_MAIL_DETAIL}
    assert not called


def test_validation_errors_follow_the_required_order(bug_report_client):
    _, client, _ = bug_report_client
    cases = (
        ({"subject": "  ", "goal": "x" * 10001}, "Betreff fehlt"),
        ({"subject": "x" * 201, "goal": ""}, "Betreff ist zu lang (max. 200 Zeichen)"),
        ({"goal": "  ", "expected": "\n", "actual": "\t"}, "Beantworte mindestens eine Frage"),
        ({"goal": "x" * 10001, "expected": "Antwort"}, "Text ist zu lang (max. 10000 Zeichen je Frage)"),
    )

    for fields, detail in cases:
        response = client.post("/api/v1/bug-reports", json=_payload(**fields))
        assert response.status_code == 422
        assert response.json() == {"detail": detail}


def test_subject_newlines_cannot_inject_headers(bug_report_client, db_engine, monkeypatch):
    _, client, _ = bug_report_client
    with db_engine.begin() as connection:
        create_test_user(connection, "admin@example.com", "admin")
    contents = []
    from marathon.server import mail

    monkeypatch.setattr(
        mail, "deliver_mail", lambda settings, recipients, content: contents.append(content)
    )

    response = client.post(
        "/api/v1/bug-reports",
        json=_payload(subject="  Titel\r\nBcc: attacker@example.com  "),
    )

    assert response.status_code == 200
    assert contents[0].subject == "Bug-Report: Titel Bcc: attacker@example.com"
    assert "\r" not in contents[0].subject and "\n" not in contents[0].subject


def test_mail_error_returns_fixed_text_and_logs_no_report_content(
    bug_report_client, db_engine, monkeypatch, caplog
):
    _, client, _ = bug_report_client
    with db_engine.begin() as connection:
        create_test_user(connection, "admin@example.com", "admin")

    def fail_delivery(*args):
        raise MailError("private transport reason")

    from marathon.server import mail

    monkeypatch.setattr(mail, "deliver_mail", fail_delivery)
    caplog.set_level(logging.WARNING, logger="marathon.server.api.bug_report")
    response = client.post(
        "/api/v1/bug-reports",
        json=_payload(
            goal="ReportSecret-8931",
            expected="ExpectedSecret-8931",
            actual="ActualSecret-8931",
        ),
    )

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Der Bug-Report konnte nicht gesendet werden. Versuche es später erneut."
    }
    assert "private transport reason" in caplog.text
    for secret in ("ReportSecret-8931", "ExpectedSecret-8931", "ActualSecret-8931"):
        assert secret not in response.text
        assert secret not in caplog.text


def test_emergency_account_uses_server_identity(bug_report_client, db_engine, monkeypatch):
    app, client, _ = bug_report_client
    with db_engine.begin() as connection:
        set_server_email(connection, "server@example.com")
    app.dependency_overrides[current_user] = lambda: AuthUser(
        emergency_user_id, "", "", "admin", "server-session"
    )

    contents = []
    from marathon.server import mail

    monkeypatch.setattr(
        mail, "deliver_mail", lambda settings, recipients, content: contents.append(content)
    )

    response = client.post("/api/v1/bug-reports", json=_payload())

    assert response.status_code == 200
    assert "Von: Server <server@example.com>" in contents[0].text


def test_bug_report_routes_require_authentication(db_engine):
    app = create_app(engine=db_engine, auth_config=AuthConfig())
    with TestClient(app, base_url="https://testserver") as client:
        status = client.get("/api/v1/bug-reports/status")
        response = client.post("/api/v1/bug-reports", json=_payload())

    assert status.status_code == 401
    assert response.status_code == 401
    assert status.json() == {"detail": "Nicht angemeldet"}
    assert response.json() == {"detail": "Nicht angemeldet"}
