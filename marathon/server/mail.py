"""SMTP email delivery for Marathon."""

# IMPORTS
import argparse
import base64
import json
import logging
import os
import smtplib
import socket
import ssl
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Sequence
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path
from threading import Event, Lock, Timer

from marathon.server import config as server_config
from marathon.server import mail_templates
from marathon.server import microsoft365
from marathon.server.mail_templates import MailContent
from marathon.server.config import (
    ConfigError,
    MailSettings,
    Microsoft365Config,
    SmtpConfig,
    default_config_file,
    load_server_config,
    normalize_email,
    pg_password_file,
)
from marathon.server.db.engine import create_db_engine, read_password
from marathon.server.db.settings_writes import get_mail_settings

# CONFIG
app_name = "marathon-mail"
app_version = "2.0.0"
smtp_timeout_s = 10.0
_logo_path = Path(__file__).with_name("mail_logo.png")
not_configured_error = "Mailversand ist nicht eingerichtet (Einstellungen → Mailversand)"
graph_send_url = "https://graph.microsoft.com/v1.0/me/sendMail"


# FUNC
class MailError(Exception):
    """An SMTP delivery failure safe to show without exposing credentials."""


def _recipient_list(to_address: str | Sequence[str]) -> list[str]:
    return [to_address] if isinstance(to_address, str) else list(to_address)


def _read_inline_logo(html: str | None) -> bytes | None:
    if html is None or f"cid:{mail_templates.logo_cid}" not in html:
        return None
    try:
        return _logo_path.read_bytes()
    except OSError as error:
        logging.getLogger("marathon.server.mail").warning(
            "Mail-Logo nicht lesbar (%s); Versand ohne Logo", type(error).__name__
        )
        return None


def read_smtp_password(file: Path | None = None) -> str:
    """Read the SMTP password from the local password file."""
    password_file = server_config.smtp_password_file if file is None else file
    try:
        return password_file.read_text(encoding="utf-8").rstrip()
    except FileNotFoundError:
        return ""


def smtp_password_is_set() -> bool:
    """Return whether the local password file contains a non-empty password."""
    try:
        return bool(server_config.smtp_password_file.read_text(encoding="utf-8").rstrip())
    except OSError:
        return False


def write_smtp_password(password: str) -> None:
    """Atomically replace the local password file, removing temporary files on failure."""
    password_file = server_config.smtp_password_file
    password_file.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=password_file.parent,
            prefix=f".{password_file.name}.",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            if os.name == "posix":
                os.fchmod(temporary_file.fileno(), 0o600)
            temporary_file.write(password)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, password_file)
    except BaseException:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
        raise


def send_mail(
    config: SmtpConfig,
    to_address: str | Sequence[str],
    subject: str,
    body: str,
    *,
    html: str | None = None,
    password: str | None = None,
    smtp_factory=smtplib.SMTP,
    smtp_ssl_factory=smtplib.SMTP_SSL,
    timeout_s: float = smtp_timeout_s,
) -> None:
    """Send a plain-text email using the configured SMTP server."""
    if config.encryption not in server_config.smtp_encryptions:
        raise MailError("Mailversand: Verschlüsselung muss none, starttls oder tls sein")
    if not config.configured:
        raise MailError(not_configured_error)
    if config.username and password is None:
        password = read_smtp_password()
    if config.username and not password:
        raise MailError("SMTP-Passwort fehlt (Einstellungen → Mailversand)")

    recipients = _recipient_list(to_address)
    logo = _read_inline_logo(html)
    message = EmailMessage()
    message["From"] = formataddr((config.from_name, config.from_address))
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid()
    message.set_content(body)
    if html is not None:
        message.add_alternative(html, subtype="html")
        if logo is not None:
            message.get_payload()[-1].add_related(
                logo,
                maintype="image",
                subtype="png",
                cid=f"<{mail_templates.logo_cid}>",
                filename="marathon.png",
                disposition="inline",
            )

    started = time.monotonic()
    smtp = None
    timer = None
    timed_out = Event()
    timeout_message = f"Zeitlimit von {timeout_s:g} s überschritten"
    try:
        factory = smtp_ssl_factory if config.encryption == "tls" else smtp_factory
        factory_kwargs = {"timeout": timeout_s}
        if config.encryption == "tls":
            factory_kwargs["context"] = ssl.create_default_context()
        smtp = factory(**factory_kwargs)
        remaining = timeout_s - (time.monotonic() - started)
        if remaining <= 0:
            raise MailError(timeout_message)

        def stop_smtp() -> None:
            timed_out.set()
            current_socket = getattr(smtp, "sock", None)
            if current_socket is not None:
                try:
                    current_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        timer = Timer(remaining, stop_smtp)
        timer.name = "marathon-mail-timeout"
        timer.daemon = True
        timer.start()

        smtp.connect(config.host, config.port)
        if timed_out.is_set():
            raise MailError(timeout_message)
        if config.encryption == "starttls":
            smtp.starttls(context=ssl.create_default_context())
        if config.username:
            smtp.login(config.username, password)
        refused = smtp.send_message(message)
        if isinstance(refused, dict) and refused:
            logging.getLogger("marathon.server.mail").warning(
                "Mailversand: %d Empfänger abgelehnt", len(refused)
            )
        smtp.quit()
        if timed_out.is_set():
            raise MailError(timeout_message)
    except (smtplib.SMTPException, OSError, ssl.SSLError) as error:
        if timed_out.is_set() or isinstance(error, (socket.timeout, TimeoutError)):
            raise MailError(timeout_message) from error
        detail = str(error).splitlines()[0]
        if password:
            detail = detail.replace(password, "[geschützt]")
        raise MailError(f"{type(error).__name__}: {detail}") from error
    finally:
        if timer is not None:
            timer.cancel()
            timer.join(timeout=1)
        if smtp is not None:
            smtp.close()


def send_graph_mail(
    config: Microsoft365Config,
    to_address: str | Sequence[str],
    subject: str,
    body: str,
    *,
    html: str | None = None,
    transport: microsoft365.Transport | None = None,
    timeout_s: float = smtp_timeout_s,
) -> None:
    """Send a plain-text email through Microsoft Graph within one deadline."""
    deadline = time.monotonic() + timeout_s
    request_transport = microsoft365.http_request if transport is None else transport
    recipients = _recipient_list(to_address)
    logo = _read_inline_logo(html)

    def remaining_time() -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MailError(f"Zeitlimit von {timeout_s:g} s überschritten")
        return remaining

    def request(token: str) -> tuple[int, bytes]:
        message = {
            "subject": subject,
            "body": {
                "contentType": "HTML" if html is not None else "Text",
                "content": html if html is not None else body,
            },
            "toRecipients": [
                {"emailAddress": {"address": address}} for address in recipients
            ],
        }
        if logo is not None:
            message["attachments"] = [
                {
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": "marathon.png",
                    "contentType": "image/png",
                    "contentBytes": base64.b64encode(logo).decode("ascii"),
                    "contentId": mail_templates.logo_cid,
                    "isInline": True,
                }
            ]
        payload = {"message": message, "saveToSentItems": False}
        return request_transport(
            "POST",
            graph_send_url,
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            remaining_time(),
        )

    try:
        token = microsoft365.access_token(config, transport=transport, timeout_s=remaining_time())
        status, response_body = request(token)
        if status == 401:
            token = microsoft365.access_token(
                config, transport=transport, timeout_s=remaining_time(), force_refresh=True
            )
            status, response_body = request(token)
        if status == 202:
            microsoft365.set_last_error(None)
            return
        error_code = "unbekannt"
        try:
            error = json.loads(response_body.decode("utf-8")).get("error", {})
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and code and token not in code:
                error_code = code
        except (AttributeError, UnicodeError, json.JSONDecodeError):
            pass
        message = f"Microsoft 365: Versand fehlgeschlagen (HTTP {status}: {error_code})"
        microsoft365.set_last_error(message)
        raise MailError(message)
    except microsoft365.Microsoft365Error as error:
        microsoft365.set_last_error(str(error))
        raise MailError(str(error)) from error


def deliver_mail(settings: MailSettings, to_address: str | Sequence[str], content: MailContent) -> None:
    """Send a mail content object through the configured transport."""
    if settings.method == "smtp":
        send_mail(settings.smtp, to_address, content.subject, content.text, html=content.html)
        return
    if settings.method == "microsoft365":
        if not settings.microsoft365.configured or not settings.microsoft365.account:
            raise MailError(not_configured_error)
        send_graph_mail(
            settings.microsoft365, to_address, content.subject, content.text, html=content.html
        )
        return
    raise MailError(not_configured_error)



class MailSender:
    """Submit email delivery to a small background pool and never wait on shutdown."""

    def __init__(self, max_workers: int = 2, send=deliver_mail):
        self._send = send
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="marathon-mail")
        self._lock = Lock()
        self._closed = False
        self._logger = logging.getLogger("marathon.server.mail")

    def submit(self, settings: MailSettings, to_address: str | Sequence[str], content: MailContent) -> None:
        """Queue a message without waiting for delivery, logging failures."""
        def deliver() -> None:
            try:
                self._send(settings, to_address, content)
            except Exception as error:
                self._logger.warning("Mailversand an %s fehlgeschlagen (%s)", to_address, type(error).__name__)

        with self._lock:
            if self._closed:
                return
            try:
                self._executor.submit(deliver)
            except RuntimeError as error:
                self._logger.warning("Mailversand an %s fehlgeschlagen (%s)", to_address, type(error).__name__)

    def close(self) -> None:
        """Stop accepting messages and cancel queued work without waiting for active sends."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)


# MAIN
def main(argv: list[str] | None = None, config_file: Path = default_config_file) -> int:
    parser = argparse.ArgumentParser(description="Testet den Mailversand von Marathon.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    test_parser = subparsers.add_parser("test", help="Eine Testmail senden")
    test_parser.add_argument("address")
    args = parser.parse_args(argv)

    try:
        address = normalize_email(args.address)
    except ValueError:
        print("Fehler: Bitte eine gültige E-Mail-Adresse eingeben", file=sys.stderr)
        return 2
    try:
        config = load_server_config(config_file)
    except ConfigError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    try:
        engine = create_db_engine(config.database, read_password(pg_password_file))
        try:
            with engine.connect() as connection:
                settings = get_mail_settings(connection)
        finally:
            engine.dispose()
    except Exception:
        print("Fehler: SMTP-Einstellungen konnten nicht aus der Datenbank gelesen werden", file=sys.stderr)
        return 1
    if not settings.configured:
        print(f"Fehler: {not_configured_error}", file=sys.stderr)
        return 1
    try:
        deliver_mail(settings, address, mail_templates.test_mail())
    except MailError as error:
        if str(error) == not_configured_error:
            print(f"Fehler: {error}", file=sys.stderr)
        else:
            print(f"Fehler: Testmail nicht gesendet: {error}", file=sys.stderr)
        return 1
    print(f"Testmail an {address} gesendet")
    return 0


# EXEC
if __name__ == "__main__":
    sys.exit(main())
