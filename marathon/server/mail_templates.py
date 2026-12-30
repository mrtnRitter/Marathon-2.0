"""Standard-library mail templates for Marathon."""

# IMPORTS
from dataclasses import dataclass
import html

# CONFIG
app_name = "marathon-mail-templates"
app_version = "2.0.0"


# TYPES
@dataclass(frozen=True)
class MailContent:
    """A mail's subject, plain-text body, and HTML alternative."""

    subject: str
    text: str
    html: str


# FUNC
def _escape(value: str) -> str:
    return html.escape(value, quote=True)


def _document(content: str) -> str:
    return f"""<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
</head>
<body style="margin:0;padding:0;background-color:#0e1014;color:#d5dae2;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" bgcolor="#0e1014" style="width:100%;background-color:#0e1014;border-collapse:collapse;">
<tr><td align="center" bgcolor="#0e1014" style="padding:32px 12px;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;">
<table role="presentation" width="560" cellspacing="0" cellpadding="0" border="0" bgcolor="#14171d" style="width:100%;max-width:560px;background-color:#14171d;border:1px solid #242a33;border-collapse:collapse;">
<tr><td bgcolor="#14171d" style="padding:24px 28px 16px;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;"><span style="color:#ff7a1a;font-size:20px;font-weight:bold;">marathon</span></td></tr>
<tr><td bgcolor="#14171d" style="padding:8px 28px 28px;color:#d5dae2;font-size:14px;line-height:1.6;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;">{content}</td></tr>
<tr><td bgcolor="#14171d" style="padding:16px 28px 24px;border-top:1px solid #242a33;color:#8b95a4;font-size:12px;line-height:1.5;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;">Gesendet von Marathon</td></tr>
</table>
</td></tr>
</table>
</body>
</html>"""


def login_code_mail(code: str, ttl_minutes: int) -> MailContent:
    """Build a sign-in code email with both plain-text and HTML bodies."""
    text = (
        f"Dein Anmeldecode für Marathon:\n\n{code}\n\nDer Code gilt {ttl_minutes} Minuten.\n\n"
        "Falls Du keine Anmeldung angefordert hast, ignoriere diese E-Mail.\n\nGesendet von Marathon\n"
    )
    safe_code = _escape(code)
    safe_ttl = _escape(str(ttl_minutes))
    content = (
        '<p style="margin:0 0 16px;">Dein Anmeldecode für Marathon:</p>'
        '<table role="presentation" cellspacing="0" cellpadding="0" border="0" style="margin:0 0 20px;border-collapse:collapse;">'
        f'''<tr><td align="center" bgcolor="#14171d" style="padding:10px 14px;font-size: 28px; letter-spacing: 6px; border: 1px solid #ff7a1a;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;">{safe_code}</td></tr>'''
        '</table>'
        f'<p style="margin:0 0 16px;">Der Code gilt {safe_ttl} Minuten.</p>'
        '<p style="margin:0;">Falls Du keine Anmeldung angefordert hast, ignoriere diese E-Mail.</p>'
    )
    return MailContent(f"{code} ist Dein Marathon-Code", text, _document(content))


def invitation_mail(inviter_name: str | None, email: str, link: str) -> MailContent:
    """Build an invitation email, requiring a secure invitation URL."""
    if not link.startswith("https://"):
        raise ValueError("Einladungslink muss mit https:// beginnen")
    name = (inviter_name or "").strip()
    lead = (
        f"{name} hat Dich eingeladen, Marathon beizutreten."
        if name
        else "Du wurdest eingeladen, Marathon beizutreten."
    )
    subject = f"{name} hat Dich zu Marathon eingeladen" if name else "Du wurdest zu Marathon eingeladen"
    text = (
        f"{lead}\n\nEinladung annehmen: {link}\n\n"
        f"Du meldest Dich mit {email} und einem Code an, den wir Dir per E-Mail schicken.\n\n"
        "Falls Du keine Einladung erwartet hast, kannst Du diese E-Mail ignorieren.\n\nGesendet von Marathon\n"
    )
    safe_lead = _escape(lead)
    safe_email = _escape(email)
    safe_link = _escape(link)
    content = (
        f'<p style="margin:0 0 20px;">{safe_lead}</p>'
        '<table role="presentation" cellspacing="0" cellpadding="0" border="0" style="margin:0 0 20px;border-collapse:collapse;">'
        f'''<tr><td bgcolor="#ff7a1a" style="background-color:#ff7a1a;padding:12px 18px;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;"><a href="{safe_link}" style="color:#111318;font-weight:bold;text-decoration:none;font-family:'JetBrains Mono', Consolas, 'Courier New', monospace;">Einladung annehmen</a></td></tr>'''
        '</table>'
        f'<p style="margin:0 0 16px;">Du meldest Dich mit {safe_email} und einem Code an, den wir Dir per E-Mail schicken.</p>'
        '<p style="margin:0;">Falls Du keine Einladung erwartet hast, kannst Du diese E-Mail ignorieren.</p>'
    )
    return MailContent(subject, text, _document(content))


def test_mail() -> MailContent:
    """Build the plain-text and HTML test email."""
    text = "Der Mailversand von Marathon funktioniert.\n\nGesendet von Marathon\n"
    content = '<p style="margin:0;">Der Mailversand von Marathon funktioniert.</p>'
    return MailContent("Marathon: Testmail", text, _document(content))
