"""Tests for Marathon SMTP delivery without network access."""

# IMPORTS
import base64
import json
import logging
import re
import smtplib
import ssl
import socket
import threading
import time
from email.message import EmailMessage

import pytest

from marathon.server.config import SmtpConfig
from marathon.server import mail
from marathon.server.mail_templates import MailContent, bug_report_mail, test_mail as build_test_mail


# FUNC
class FakeSMTP:
    def __init__(self, *, timeout, context=None):
        self.created = (timeout, context)
        self.calls = []
        self.error = None
        self.sock = None
        self.__class__.instances.append(self)

    instances = []

    def connect(self, host, port):
        self.calls.append(("connect", host, port))
        return 220, b"ready"

    def starttls(self, *, context):
        self.calls.append(("starttls", context))

    def login(self, username, password):
        self.calls.append(("login", username, password))

    def send_message(self, message):
        self.calls.append(("send_message", message))
        if self.error:
            raise self.error
        return getattr(self, "refused", {})

    def quit(self):
        self.calls.append(("quit",))

    def close(self):
        self.calls.append(("close",))


def _factory_with_error(error):
    def factory(*, timeout, **kwargs):
        smtp = FakeSMTP(timeout=timeout, **kwargs)
        smtp.error = error
        return smtp
    return factory


@pytest.fixture
def local_smtp_server():
    servers = []

    def start(*, trickle=False):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.1)
        stop = threading.Event()
        accepted = []

        def serve():
            connection = None
            try:
                while not stop.is_set():
                    try:
                        connection, _ = listener.accept()
                        accepted.append(connection)
                        break
                    except socket.timeout:
                        continue
                if connection is None:
                    return
                connection.settimeout(0.2)
                if trickle:
                    connection.sendall(b"220 ")
                    while not stop.wait(0.1):
                        connection.sendall(b"x")
                else:
                    stop.wait(30)
            except OSError:
                pass
            finally:
                if connection is not None:
                    try:
                        connection.close()
                    except OSError:
                        pass

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()

        def close():
            stop.set()
            for connection in accepted:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    connection.close()
                except OSError:
                    pass
            try:
                listener.close()
            except OSError:
                pass
            thread.join(timeout=2)

        servers.append(close)
        return listener.getsockname()[1], close

    yield start
    for close in servers:
        close()

def mail_settings(**changes):
    values = {
        "host": "smtp.example.test",
        "port": 587,
        "username": "marathon@example.test",
        "encryption": "starttls",
        "from_address": "marathon@example.test",
        "from_name": "Marathon",
    }
    values.update(changes)
    return SmtpConfig(**values)


def test_send_mail_starttls():
    FakeSMTP.instances.clear()
    mail.send_mail(mail_settings(), "to@example.test", "Subject", "Body", html="<p>HTML body</p>", password="geheim", smtp_factory=FakeSMTP)
    smtp = FakeSMTP.instances[-1]
    assert smtp.created == (10.0, None)
    assert [call[0] for call in smtp.calls] == [
        "connect", "starttls", "login", "send_message", "quit", "close"
    ]
    assert smtp.calls[0] == ("connect", "smtp.example.test", 587)
    assert smtp.calls[2] == ("login", "marathon@example.test", "geheim")
    message = smtp.calls[3][1]
    assert isinstance(message, EmailMessage)
    assert message["From"] == "Marathon <marathon@example.test>"
    assert message["To"] == "to@example.test"
    assert message["Subject"] == "Subject"
    assert message.get_content_type() == "multipart/alternative"
    parts = list(message.iter_parts())
    assert [part.get_content_type() for part in parts] == ["text/plain", "text/html"]
    assert parts[0].get_content().strip() == "Body"
    assert parts[1].get_content().strip() == "<p>HTML body</p>"


def test_send_mail_without_encryption():
    FakeSMTP.instances.clear()
    mail.send_mail(
        mail_settings(username="", encryption="none"), "to@example.test", "Subject", "Body", smtp_factory=FakeSMTP
    )
    assert [call[0] for call in FakeSMTP.instances[-1].calls] == [
        "connect", "send_message", "quit", "close"
    ]


def test_send_mail_implicit_tls():
    FakeSMTP.instances.clear()
    smtp_calls = []
    ssl_calls = []

    def smtp_factory(**kwargs):
        smtp_calls.append(kwargs)
        return FakeSMTP(**kwargs)

    def ssl_factory(*, timeout, context):
        ssl_calls.append((timeout, context))
        return FakeSMTP(timeout=timeout, context=context)

    mail.send_mail(
        mail_settings(encryption="tls"), "to@example.test", "Subject", "Body",
        password="geheim", smtp_factory=smtp_factory, smtp_ssl_factory=ssl_factory,
    )
    assert smtp_calls == []
    assert FakeSMTP.instances[-1].created[0] == 10.0
    assert len(ssl_calls) == 1
    assert isinstance(ssl_calls[0][1], ssl.SSLContext)
    assert [call[0] for call in FakeSMTP.instances[-1].calls] == [
        "connect", "login", "send_message", "quit", "close"
    ]


def test_send_mail_unknown_encryption():
    factory_calls = []

    def factory(*args, **kwargs):
        factory_calls.append((args, kwargs))
        return FakeSMTP(*args, **kwargs)

    with pytest.raises(mail.MailError, match="Mailversand: Verschlüsselung muss none, starttls oder tls sein"):
        mail.send_mail(
            mail_settings(encryption="ssl"), "to@example.test", "Subject", "Body",
            smtp_factory=factory, smtp_ssl_factory=factory,
        )
    assert factory_calls == []


def test_send_mail_not_configured():
    with pytest.raises(mail.MailError, match="Mailversand ist nicht eingerichtet"):
        mail.send_mail(mail_settings(host=""), "to@example.test", "Subject", "Body", smtp_factory=FakeSMTP)


def test_send_mail_missing_password(tmp_path, monkeypatch):
    monkeypatch.setattr(mail, "read_smtp_password", lambda: "")
    with pytest.raises(mail.MailError, match=r"SMTP-Passwort fehlt \(Einstellungen → Mailversand\)"):
        mail.send_mail(
            mail_settings(), "to@example.test", "Subject", "Body", password=None,
            smtp_factory=FakeSMTP,
        )


def test_send_mail_error_hides_password():
    error = smtplib.SMTPAuthenticationError(535, b"bad geheim")
    with pytest.raises(mail.MailError) as caught:
        mail.send_mail(
            mail_settings(), "to@example.test", "Subject", "Body", password="geheim",
            smtp_factory=_factory_with_error(error),
        )
    assert "geheim" not in str(caught.value)
    assert "[geschützt]" in str(caught.value)


def test_send_mail_timeout():
    with pytest.raises(mail.MailError, match=r"Zeitlimit von 10 s überschritten"):
        mail.send_mail(
            mail_settings(), "to@example.test", "Subject", "Body", password="pw",
            smtp_factory=_factory_with_error(socket.timeout("timed out")),
        )


def test_send_mail_stops_after_timeout_before_socket_exists():
    class DelayedConnectSMTP(FakeSMTP):
        def connect(self, host, port):
            super().connect(host, port)
            time.sleep(0.1)

    FakeSMTP.instances.clear()
    with pytest.raises(mail.MailError, match=r"Zeitlimit von 0\.02 s überschritten"):
        mail.send_mail(
            mail_settings(), "to@example.test", "Subject", "Body", password="pw",
            smtp_factory=DelayedConnectSMTP, timeout_s=0.02,
        )

    assert [call[0] for call in FakeSMTP.instances[-1].calls] == ["connect", "close"]


def test_read_smtp_password_reads_only_file(tmp_path, monkeypatch):
    password_file = tmp_path / "smtp.pass"
    password_file.write_text("pw\n", encoding="utf-8")
    monkeypatch.setattr(mail.server_config, "smtp_password_file", password_file)
    monkeypatch.setenv("MARATHON_SMTP_PASSWORD", "env-pw")
    assert mail.read_smtp_password() == "pw"
    assert mail.read_smtp_password(tmp_path / "missing") == ""


def test_password_env_is_ignored(tmp_path, monkeypatch):
    password_file = tmp_path / "missing-smtp.pass"
    monkeypatch.setattr(mail.server_config, "smtp_password_file", password_file)
    monkeypatch.setenv("MARATHON_SMTP_PASSWORD", "env-pw")
    assert mail.read_smtp_password() == ""
    assert mail.smtp_password_is_set() is False


def test_send_mail_leaves_no_timer_thread():
    mail.send_mail(
        mail_settings(), "to@example.test", "Subject", "Body", password="pw",
        smtp_factory=FakeSMTP,
    )
    assert not any(
        thread.name == "marathon-mail-timeout" and thread.is_alive()
        for thread in threading.enumerate()
    )


def test_mail_watchdog_shuts_current_call_socket_only():
    class TrackedSocket:
        def __init__(self):
            self.shutdown_called = threading.Event()

        def shutdown(self, _how):
            self.shutdown_called.set()

    class ReplacingSMTP(FakeSMTP):
        def __init__(self, *, timeout, context=None, plain_socket, tls_socket, on_starttls):
            super().__init__(timeout=timeout, context=context)
            self.plain_socket = plain_socket
            self.tls_socket = tls_socket
            self.on_starttls = on_starttls

        def connect(self, host, port):
            super().connect(host, port)
            self.sock = self.plain_socket

        def starttls(self, *, context):
            super().starttls(context=context)
            self.sock = self.tls_socket
            self.on_starttls()

    first_plain, first_tls = TrackedSocket(), TrackedSocket()
    second_plain, second_tls = TrackedSocket(), TrackedSocket()
    first_tls_ready = threading.Event()
    second_tls_ready = threading.Event()
    release_second = threading.Event()
    results = {}

    def first_starttls():
        first_tls_ready.set()
        if not first_tls.shutdown_called.wait(1):
            raise AssertionError("the active TLS socket was not shut down")
        raise OSError("socket closed")

    def second_starttls():
        second_tls_ready.set()
        if second_tls.shutdown_called.wait(1):
            raise OSError("another SMTP call shut down this socket")
        if not release_second.wait(1):
            raise AssertionError("second SMTP call was not released")

    def factory(plain_socket, tls_socket, on_starttls):
        return lambda **kwargs: ReplacingSMTP(
            **kwargs, plain_socket=plain_socket, tls_socket=tls_socket, on_starttls=on_starttls
        )

    def send(label, smtp_factory, timeout_s):
        try:
            mail.send_mail(
                mail_settings(), "to@example.test", "Subject", "Body", password="pw",
                smtp_factory=smtp_factory, timeout_s=timeout_s,
            )
        except Exception as error:
            results[label] = error
        else:
            results[label] = None

    first = threading.Thread(
        target=send,
        args=("first", factory(first_plain, first_tls, first_starttls), 0.5),
    )
    second = threading.Thread(
        target=send,
        args=("second", factory(second_plain, second_tls, second_starttls), 2.0),
    )
    first.start()
    assert first_tls_ready.wait(1)
    second.start()
    try:
        assert second_tls_ready.wait(1)
        first.join(2)
    finally:
        release_second.set()
        first.join(1)
        second.join(2)

    assert not first.is_alive()
    assert not second.is_alive()
    assert isinstance(results["first"], mail.MailError)
    assert str(results["first"]) == "Zeitlimit von 0.5 s überschritten"
    assert results["second"] is None
    assert first_tls.shutdown_called.is_set()
    assert not first_plain.shutdown_called.is_set()
    assert not second_plain.shutdown_called.is_set()
    assert not second_tls.shutdown_called.is_set()


def test_send_mail_total_timeout_with_silent_server(local_smtp_server):
    port, close_server = local_smtp_server()
    before = time.monotonic()
    try:
        with pytest.raises(mail.MailError, match=r"Zeitlimit von 0\.5 s überschritten"):
            mail.send_mail(
                mail_settings(host="127.0.0.1", port=port, username=""),
                "to@example.test", "Subject", "Body", timeout_s=0.5,
            )
    finally:
        close_server()
    assert time.monotonic() - before < 2


def test_send_mail_total_timeout_with_trickling_server(local_smtp_server):
    port, close_server = local_smtp_server(trickle=True)
    caught = []

    def send():
        try:
            mail.send_mail(
                mail_settings(host="127.0.0.1", port=port, username=""),
                "to@example.test", "Subject", "Body", timeout_s=0.5,
            )
        except Exception as error:
            caught.append(error)

    thread = threading.Thread(target=send)
    before = time.monotonic()
    thread.start()
    thread.join(5)
    elapsed = time.monotonic() - before
    if thread.is_alive():
        close_server()
        thread.join(2)
    assert not thread.is_alive()
    assert not any(thread.name == "marathon-mail-timeout" and thread.is_alive() for thread in threading.enumerate())
    assert elapsed < 2
    assert len(caught) == 1
    assert str(caught[0]) == "Zeitlimit von 0.5 s überschritten"



def test_mail_sender_submit_returns_immediately():
    started = threading.Event()
    release = threading.Event()

    def blocked_send(*args):
        started.set()
        release.wait(2)

    sender = mail.MailSender(send=blocked_send)
    try:
        before = time.monotonic()
        sender.submit(mail_settings(), "to@example.test", MailContent("Subject", "Body", "<p>Body</p>"))
        elapsed = time.monotonic() - before
        assert elapsed < 0.5
        assert started.wait(1)
        before_close = time.monotonic()
        sender.close()
        assert time.monotonic() - before_close < 1
    finally:
        release.set()
        sender.close()


def test_mail_sender_logs_failure_without_exception_details(caplog):
    done = threading.Event()
    secret_code = "123456"

    def fail(*args):
        try:
            raise mail.MailError(secret_code)
        finally:
            done.set()

    sender = mail.MailSender(send=fail)
    with caplog.at_level(logging.WARNING, logger="marathon.server.mail"):
        sender.submit(mail_settings(), "to@example.test", MailContent("Subject", "Body", "<p>Body</p>"))
        assert done.wait(1)
        deadline = time.monotonic() + 1
        expected = "Mailversand an to@example.test fehlgeschlagen (MailError)"
        while expected not in caplog.text and time.monotonic() < deadline:
            time.sleep(0.01)
        sender.close()
    assert expected in caplog.text
    assert secret_code not in caplog.text


def test_mail_main_test_command(tmp_path, monkeypatch, capsys):
    from contextlib import nullcontext

    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        '[smtp]\nhost = "stale.example.test"\nfrom_address = "stale@example.test"\n',
        encoding="utf-8",
    )
    database_smtp = mail_settings(host="database.example.test", from_address="database@example.test")

    class FakeEngine:
        def connect(self):
            return nullcontext(object())

        def dispose(self):
            pass

    monkeypatch.setattr(mail, "read_password", lambda path: "test-db-password", raising=False)
    monkeypatch.setattr(mail, "create_db_engine", lambda database, password: FakeEngine())
    from marathon.server.config import MailSettings
    database_settings = MailSettings(smtp=database_smtp)
    monkeypatch.setattr(mail, "get_mail_settings", lambda connection: database_settings)
    sent = []
    monkeypatch.setattr(mail, "deliver_mail", lambda settings, address, content: sent.append((settings, address, content)))
    assert mail.main(["test", "Max@Example.Test"], config_file=config_file) == 0
    assert capsys.readouterr().out.strip() == "Testmail an max@example.test gesendet"
    assert sent[0][0] == database_settings
    assert sent[0] == (database_settings, "max@example.test", build_test_mail())

    def fail(*args, **kwargs):
        raise mail.MailError("SMTP abgelehnt")
    monkeypatch.setattr(mail, "deliver_mail", fail)
    assert mail.main(["test", "max@example.test"], config_file=config_file) == 1
    assert "Fehler: Testmail nicht gesendet:" in capsys.readouterr().err
    assert mail.main(["test", "keine-adresse"], config_file=config_file) == 2
    assert "Fehler: Bitte eine gültige E-Mail-Adresse eingeben" in capsys.readouterr().err


def test_mail_main_passes_database_password(tmp_path, monkeypatch):
    from contextlib import nullcontext

    config_file = tmp_path / "marathon.toml"
    config_file.write_text('[database]\nport = 5544\n', encoding="utf-8")
    database = mail.load_server_config(config_file).database
    captured = {}

    class FakeEngine:
        def connect(self):
            return nullcontext(object())

        def dispose(self):
            pass

    monkeypatch.setattr(mail, "read_password", lambda path: "postgres-secret", raising=False)
    monkeypatch.setattr(
        mail,
        "create_db_engine",
        lambda config, password: captured.update(config=config, password=password) or FakeEngine(),
    )
    from marathon.server.config import MailSettings
    monkeypatch.setattr(mail, "get_mail_settings", lambda connection: MailSettings(smtp=mail_settings()))
    monkeypatch.setattr(mail, "deliver_mail", lambda *args, **kwargs: None)

    assert mail.main(["test", "admin@example.test"], config_file=config_file) == 0
    assert captured == {"config": database, "password": "postgres-secret"}


def test_deliver_mail_routes_smtp_and_microsoft365(monkeypatch):
    from marathon.server.config import MailSettings, Microsoft365Config

    calls = []
    monkeypatch.setattr(mail, "send_mail", lambda *args, **kwargs: calls.append(("smtp", args, kwargs)))
    monkeypatch.setattr(mail, "send_graph_mail", lambda *args, **kwargs: calls.append(("microsoft365", args, kwargs)))
    smtp = mail_settings()
    m365 = Microsoft365Config("tenant", "client", "admin@example.test")
    content = MailContent("Subject", "Body", "<p>Body</p>")
    mail.deliver_mail(MailSettings("smtp", smtp, m365), "to@example.test", content)
    mail.deliver_mail(MailSettings("microsoft365", smtp, m365), "to@example.test", content)
    assert [call[0] for call in calls] == ["smtp", "microsoft365"]
    assert calls[0][1] == (smtp, "to@example.test", "Subject", "Body")
    assert calls[0][2] == {"html": "<p>Body</p>"}
    assert calls[1][1] == (m365, "to@example.test", "Subject", "Body")
    assert calls[1][2] == {"html": "<p>Body</p>"}


def test_deliver_mail_microsoft365_requires_connection():
    from marathon.server.config import MailSettings, Microsoft365Config

    settings = MailSettings("microsoft365", mail_settings(), Microsoft365Config("tenant", "client", ""))
    with pytest.raises(mail.MailError, match=r"Mailversand ist nicht eingerichtet"):
        mail.deliver_mail(settings, "to@example.test", MailContent("Subject", "Body", "<p>Body</p>"))


def test_send_graph_mail_accepts_202_and_sets_success(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    config = Microsoft365Config("tenant", "client", "admin@example.test")
    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    microsoft365.set_last_error("old")
    requests = []

    def transport(method, url, headers, body, timeout_s):
        requests.append((method, url, headers, body, timeout_s))
        return 202, b""

    mail.send_graph_mail(config, "to@example.test", "Subject", "Body", transport=transport)
    assert microsoft365.last_error() is None
    method, url, headers, body, timeout_s = requests[0]
    assert (method, url) == ("POST", "https://graph.microsoft.com/v1.0/me/sendMail")
    assert headers == {"Authorization": "Bearer token", "Content-Type": "application/json"}
    import json
    assert json.loads(body) == {
        "message": {"subject": "Subject", "body": {"contentType": "Text", "content": "Body"},
                    "toRecipients": [{"emailAddress": {"address": "to@example.test"}}]},
        "saveToSentItems": False,
    }
    assert timeout_s <= mail.smtp_timeout_s


def test_send_graph_mail_uses_html_body_when_provided(monkeypatch):
    import json
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    requests = []

    def transport(method, url, headers, body, timeout_s):
        requests.append(json.loads(body))
        return 202, b""

    mail.send_graph_mail(
        Microsoft365Config("tenant", "client", "admin@example.test"),
        "to@example.test", "Subject", "Body", html="<p>HTML body</p>", transport=transport,
    )
    assert requests[0]["message"]["body"] == {"contentType": "HTML", "content": "<p>HTML body</p>"}


def test_send_graph_mail_refreshes_once_after_401(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    calls = []
    monkeypatch.setattr(microsoft365, "access_token", lambda config, **kwargs: calls.append(kwargs) or f"token{len(calls)}")
    responses = iter([(401, b"{}"), (202, b"")])
    headers_seen = []

    def transport(method, url, headers, body, timeout_s):
        headers_seen.append(headers["Authorization"])
        return next(responses)

    mail.send_graph_mail(Microsoft365Config("tenant", "client", "admin@example.test"), "to@example.test", "s", "b", transport=transport)
    assert [entry.get("force_refresh", False) for entry in calls] == [False, True]
    assert headers_seen == ["Bearer token1", "Bearer token2"]


def test_send_graph_mail_second_401_is_error(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    with pytest.raises(mail.MailError, match=r"Microsoft 365: Versand fehlgeschlagen \(HTTP 401: unbekannt\)"):
        mail.send_graph_mail(Microsoft365Config("tenant", "client", "a@b.test"), "to@example.test", "s", "b",
                             transport=lambda *args: (401, b"{}"))


@pytest.mark.parametrize(("body", "expected"), [
    (b'{"error": {"code": "AccessDenied"}}', "AccessDenied"),
    (b"not-json", "unbekannt"),
])
def test_send_graph_mail_server_error(body, expected, monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    message = f"Microsoft 365: Versand fehlgeschlagen (HTTP 500: {expected})"
    with pytest.raises(mail.MailError, match=re.escape(message)):
        mail.send_graph_mail(Microsoft365Config("tenant", "client", "a@b.test"), "to@example.test", "s", "b",
                             transport=lambda *args: (500, body))
    assert microsoft365.last_error() == message


def test_send_graph_mail_translates_microsoft365_error(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    def fail(*args, **kwargs):
        raise microsoft365.Microsoft365Error("safe failure")

    monkeypatch.setattr(microsoft365, "access_token", fail)
    with pytest.raises(mail.MailError, match="safe failure"):
        mail.send_graph_mail(Microsoft365Config("tenant", "client", "a@b.test"), "to@example.test", "s", "b")


def test_send_graph_mail_shares_timeout_budget_with_token_refresh(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    timeout_values = []
    monkeypatch.setattr(microsoft365, "access_token", lambda config, **kwargs: timeout_values.append(kwargs["timeout_s"]) or "token")

    def transport(method, url, headers, body, timeout_s):
        timeout_values.append(timeout_s)
        time.sleep(0.01)
        return 401 if len(timeout_values) == 2 else 202, b"{}"

    mail.send_graph_mail(Microsoft365Config("tenant", "client", "a@b.test"), "to@example.test", "s", "b",
                         transport=transport, timeout_s=0.2)
    assert all(value <= 0.2 for value in timeout_values)
    assert timeout_values[-1] < timeout_values[0]


def test_send_graph_mail_stops_when_token_exhausts_budget(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    def slow_token(*args, **kwargs):
        time.sleep(0.02)
        return "token"

    requests = []
    monkeypatch.setattr(microsoft365, "access_token", slow_token)
    with pytest.raises(mail.MailError, match=r"Zeitlimit von 0\.001 s überschritten"):
        mail.send_graph_mail(Microsoft365Config("tenant", "client", "a@b.test"), "to@example.test", "s", "b",
                             transport=lambda *args: requests.append(args), timeout_s=0.001)
    assert requests == []


def test_mail_sender_uses_deliver_mail_by_default(monkeypatch):
    from marathon.server.config import MailSettings, Microsoft365Config

    delivered = threading.Event()
    calls = []
    monkeypatch.setattr(
        mail, "send_graph_mail", lambda *args, **kwargs: (calls.append((args, kwargs)), delivered.set())
    )
    sender = mail.MailSender()
    settings = MailSettings("microsoft365", microsoft365=Microsoft365Config("tenant", "client", "admin@example.test"))
    content = MailContent("Subject", "Body", "<p>Body</p>")
    sender.submit(settings, "to@example.test", content)
    assert delivered.wait(1)
    sender.close()
    assert calls == [((settings.microsoft365, "to@example.test", "Subject", "Body"), {"html": "<p>Body</p>"})]


def test_send_mail_attaches_inline_logo_as_related_html_alternative():
    FakeSMTP.instances.clear()
    mail.send_mail(
        mail_settings(), "to@example.test", "Subject", "Body",
        html='<img src="cid:marathon-logo">', password="geheim", smtp_factory=FakeSMTP,
    )
    message = FakeSMTP.instances[-1].calls[3][1]
    assert message.get_content_type() == "multipart/alternative"
    alternatives = list(message.iter_parts())
    assert [part.get_content_type() for part in alternatives] == ["text/plain", "multipart/related"]
    related = list(alternatives[1].iter_parts())
    assert [part.get_content_type() for part in related] == ["text/html", "image/png"]
    assert related[1].get_content_disposition() == "inline"
    assert related[1].get_filename() == "marathon.png"
    assert related[1]["Content-ID"] == "<marathon-logo>"
    assert related[1].get_payload(decode=True) == mail._logo_path.read_bytes()


def test_send_mail_multiple_recipients_and_logs_refusals(caplog):
    FakeSMTP.instances.clear()
    caplog.set_level(logging.WARNING, logger="marathon.server.mail")
    mail.send_mail(
        mail_settings(username="", encryption="none"), ["one@example.test", "two@example.test"],
        "Subject", "Body", password="", smtp_factory=FakeSMTP,
    )
    smtp = FakeSMTP.instances[-1]
    assert smtp.calls[1][1]["To"] == "one@example.test, two@example.test"


def test_send_mail_partial_refusal_is_logged_as_sent(caplog, monkeypatch):
    FakeSMTP.instances.clear()
    smtp = FakeSMTP(timeout=10)
    smtp.refused = {"two@example.test": (550, b"rejected")}
    monkeypatch.setattr(FakeSMTP, "send_message", lambda self, message: (self.calls.append(("send_message", message)), self.refused)[1])
    caplog.set_level(logging.WARNING, logger="marathon.server.mail")

    mail.send_mail(
        mail_settings(username="", encryption="none"), ["one@example.test", "two@example.test"],
        "Subject", "Body", password="", smtp_factory=lambda **kwargs: smtp,
    )

    assert any("1" in record.getMessage() and "abgelehnt" in record.getMessage() for record in caplog.records)
    assert [call[0] for call in smtp.calls].count("send_message") == 1


def test_send_mail_continues_when_logo_file_is_unreadable(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(mail, "_logo_path", tmp_path / "missing.png")
    FakeSMTP.instances.clear()
    caplog.set_level(logging.WARNING, logger="marathon.server.mail")

    mail.send_mail(
        mail_settings(), "to@example.test", "Subject", "Body",
        html='<img src="cid:marathon-logo">', password="geheim", smtp_factory=FakeSMTP,
    )

    message = FakeSMTP.instances[-1].calls[3][1]
    assert [part.get_content_type() for part in message.iter_parts()] == ["text/plain", "text/html"]
    assert any("Logo" in record.getMessage() for record in caplog.records)


def test_deliver_mail_passes_recipient_sequence_unchanged(monkeypatch):
    from marathon.server.config import MailSettings, Microsoft365Config

    recipients = ["one@example.test", "two@example.test"]
    calls = []
    monkeypatch.setattr(mail, "send_mail", lambda *args, **kwargs: calls.append(("smtp", args, kwargs)))
    monkeypatch.setattr(mail, "send_graph_mail", lambda *args, **kwargs: calls.append(("microsoft365", args, kwargs)))
    smtp = mail_settings()
    m365 = Microsoft365Config("tenant", "client", "admin@example.test")
    content = bug_report_mail("Oops", "Ada", "ada@example.test", "goal", "expected", "actual")

    mail.deliver_mail(MailSettings("smtp", smtp, m365), recipients, content)
    mail.deliver_mail(MailSettings("microsoft365", smtp, m365), recipients, content)

    assert calls[0][1][1] is recipients
    assert calls[1][1][1] is recipients


def test_send_graph_mail_multiple_recipients_and_inline_logo(monkeypatch):
    import json
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    requests = []

    def transport(method, url, headers, body, timeout_s):
        requests.append(json.loads(body))
        return 202, b""

    html = '<img src="cid:marathon-logo">'
    mail.send_graph_mail(
        Microsoft365Config("tenant", "client", "admin@example.test"),
        ["one@example.test", "two@example.test"], "Subject", "Body", html=html, transport=transport,
    )
    message = requests[0]["message"]
    assert message["toRecipients"] == [
        {"emailAddress": {"address": "one@example.test"}},
        {"emailAddress": {"address": "two@example.test"}},
    ]
    assert message["attachments"] == [{
        "@odata.type": "#microsoft.graph.fileAttachment",
        "name": "marathon.png",
        "contentType": "image/png",
        "contentBytes": base64.b64encode(mail._logo_path.read_bytes()).decode("ascii"),
        "contentId": "marathon-logo",
        "isInline": True,
    }]


def test_send_graph_mail_omits_attachments_without_logo_cid(monkeypatch):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    requests = []

    def transport(method, url, headers, body, timeout_s):
        requests.append(json.loads(body))
        return 202, b""

    mail.send_graph_mail(
        Microsoft365Config("tenant", "client", "admin@example.test"),
        "one@example.test", "Subject", "Body", html="<p>plain html</p>", transport=transport,
    )
    assert "attachments" not in requests[0]["message"]


def test_send_graph_mail_continues_when_logo_file_is_unreadable(tmp_path, monkeypatch, caplog):
    from marathon.server import microsoft365
    from marathon.server.config import Microsoft365Config

    monkeypatch.setattr(mail, "_logo_path", tmp_path / "missing.png")
    monkeypatch.setattr(microsoft365, "access_token", lambda *args, **kwargs: "token")
    requests = []
    caplog.set_level(logging.WARNING, logger="marathon.server.mail")

    def transport(method, url, headers, body, timeout_s):
        requests.append(json.loads(body))
        return 202, b""

    mail.send_graph_mail(
        Microsoft365Config("tenant", "client", "admin@example.test"),
        "one@example.test", "Subject", "Body", html='<img src="cid:marathon-logo">',
        transport=transport,
    )
    assert "attachments" not in requests[0]["message"]
    assert any("Logo" in record.getMessage() for record in caplog.records)
