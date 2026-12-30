"""Authenticated bug-report status and delivery endpoints."""

# IMPORTS
import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictStr
from sqlalchemy.engine import Engine

from marathon.server import mail, mail_templates
from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth import codes
from marathon.server.auth.sessions import AuthUser
from marathon.server.config import MailSettings
from marathon.server.db import user_writes
from marathon.server.db.settings_writes import get_mail_settings

# CONFIG
app_name = "marathon-api-bug-report"
app_version = "2.0.0"
router = APIRouter(tags=["bug-reports"])
no_recipient_detail = (
    "Der Bug-Report kann nicht gesendet werden, weil kein Empfänger hinterlegt ist. "
    "Nötig ist mindestens ein Admin oder eine E-Mail-Adresse beim Konto „Server“ (Seite „Nutzer“)."
)
no_mail_detail = (
    "Der Bug-Report kann nicht gesendet werden, weil der Mailversand nicht eingerichtet ist. "
    "Bitte wende Dich an Deinen Administrator."
)
mail_error_detail = "Der Bug-Report konnte nicht gesendet werden. Versuche es später erneut."
logger = logging.getLogger("marathon.server.api.bug_report")


# TYPES
class BugReportInput(BaseModel):
    """Text fields supplied by the bug-report form."""

    subject: StrictStr
    goal: StrictStr
    expected: StrictStr
    actual: StrictStr


# FUNC
def _normalize_subject(subject: str) -> str:
    collapsed = re.sub(r"\s+", " ", subject)
    printable = "".join(character for character in collapsed if character.isprintable())
    return printable.strip()


def _availability(engine: Engine) -> tuple[list[str], MailSettings | None, str | None]:
    with engine.connect() as connection:
        recipients = user_writes.bug_report_recipients(connection)
        if not recipients:
            return [], None, no_recipient_detail
        settings = get_mail_settings(connection)
    if not settings.configured:
        return recipients, None, no_mail_detail
    return recipients, settings, None


def _validated_report(payload: BugReportInput) -> tuple[str, str, str, str]:
    subject = _normalize_subject(payload.subject)
    if not subject:
        raise HTTPException(status_code=422, detail="Betreff fehlt")
    if len(subject) > 200:
        raise HTTPException(status_code=422, detail="Betreff ist zu lang (max. 200 Zeichen)")

    goal, expected, actual = (value.strip() for value in (payload.goal, payload.expected, payload.actual))
    if not any((goal, expected, actual)):
        raise HTTPException(status_code=422, detail="Beantworte mindestens eine Frage")
    if any(len(value) > 10000 for value in (goal, expected, actual)):
        raise HTTPException(status_code=422, detail="Text ist zu lang (max. 10000 Zeichen je Frage)")
    return subject, goal, expected, actual


# ROUTES
@router.get("/bug-reports/status")
def get_bug_report_status(engine: Engine = Depends(get_engine)) -> dict[str, bool | str | None]:
    """Return whether a bug report can currently be delivered."""
    _, _, detail = _availability(engine)
    return {"available": detail is None, "detail": detail}


@router.post("/bug-reports")
def send_bug_report(
    payload: BugReportInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Validate and synchronously send one report to all configured recipients."""
    subject, goal, expected, actual = _validated_report(payload)
    recipients, settings, detail = _availability(engine)
    if detail is not None or settings is None:
        raise HTTPException(status_code=409, detail=detail)

    sender_name, sender_email = user.display_name, user.email
    if user.id == codes.emergency_user_id:
        sender_name = "Server"
        with engine.connect() as connection:
            sender_email = user_writes.server_email(connection)

    content = mail_templates.bug_report_mail(
        subject, sender_name, sender_email, goal, expected, actual
    )
    try:
        mail.deliver_mail(settings, recipients, content)
    except mail.MailError as error:
        logger.warning("Bug-Report-Versand fehlgeschlagen: %s", error)
        raise HTTPException(status_code=502, detail=mail_error_detail) from error
    return {"detail": "Bug-Report gesendet"}
