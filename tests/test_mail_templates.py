"""Tests for plain-text and HTML mail templates."""

import re

import pytest

from marathon.server.mail_templates import invitation_mail, login_code_mail, test_mail as build_test_mail


def test_login_code_mail_has_exact_text_and_one_unspaced_html_code():
    content = login_code_mail("123456", 15)

    assert content.subject == "123456 ist Dein Marathon-Code"
    assert content.text == (
        "Dein Anmeldecode für Marathon:\n\n123456\n\nDer Code gilt 15 Minuten.\n\n"
        "Falls Du keine Anmeldung angefordert hast, ignoriere diese E-Mail.\n\nGesendet von Marathon\n"
    )
    assert content.html.count("123456") == 1
    assert "1 2 3" not in content.html
    assert 'font-size: 28px' in content.html
    assert 'letter-spacing: 6px' in content.html
    assert 'border: 1px solid #ff7a1a' in content.html
    assert "Gesendet von Marathon" in content.text
    assert "Gesendet von Marathon" in content.html
    assert 'bgcolor="#0e1014"' in content.html
    assert 'bgcolor="#14171d"' in content.html
    text_cells = re.findall(r"<td\b[^>]*>", content.html)
    assert text_cells and all("font-family:" in cell for cell in text_cells)


def test_invitation_mail_with_inviter_name_escapes_values_and_links_once():
    link = "https://example.test/invite/abc"
    content = invitation_mail("Alex Beispiel", "alex@example.test", link)

    assert content.subject == "Alex Beispiel hat Dich zu Marathon eingeladen"
    assert content.text == (
        "Alex Beispiel hat Dich eingeladen, Marathon beizutreten.\n\n"
        f"Einladung annehmen: {link}\n\n"
        "Du meldest Dich mit alex@example.test und einem Code an, den wir Dir per E-Mail schicken.\n\n"
        "Falls Du keine Einladung erwartet hast, kannst Du diese E-Mail ignorieren.\n\nGesendet von Marathon\n"
    )
    assert content.html.count(link) == 1
    assert content.html.count(f'href="{link}"') == 1
    assert content.html.replace(f'href="{link}"', "").count(link) == 0
    assert "Alex Beispiel hat Dich eingeladen, Marathon beizutreten." in content.html
    assert "alex@example.test" in content.html
    assert "Einladung annehmen" in content.html
    assert "Gesendet von Marathon" in content.text
    assert "Gesendet von Marathon" in content.html


def test_invitation_mail_without_name_and_escapes_untrusted_html_values():
    link = "https://example.test/invite/abc"
    for inviter_name in (None, "  "):
        content = invitation_mail(inviter_name, "a<b@example.test", link)
        assert content.subject == "Du wurdest zu Marathon eingeladen"
        assert content.text == (
            "Du wurdest eingeladen, Marathon beizutreten.\n\n"
            f"Einladung annehmen: {link}\n\n"
            "Du meldest Dich mit a<b@example.test und einem Code an, den wir Dir per E-Mail schicken.\n\n"
            "Falls Du keine Einladung erwartet hast, kannst Du diese E-Mail ignorieren.\n\nGesendet von Marathon\n"
        )
        assert content.html.count(link) == 1
        assert content.html.count(f'href="{link}"') == 1
        assert content.html.replace(f'href="{link}"', "").count(link) == 0
        assert "a&lt;b@example.test" in content.html
        assert "Gesendet von Marathon" in content.html

    named = invitation_mail("A<b>", "a@example.test", link)
    assert named.subject == "A<b> hat Dich zu Marathon eingeladen"
    assert "A&lt;b&gt; hat Dich eingeladen, Marathon beizutreten." in named.html
    assert "A<b>" not in named.html


def test_invitation_mail_requires_https_link():
    with pytest.raises(ValueError):
        invitation_mail("Alex", "alex@example.test", "http://x")


def test_test_mail_values():
    content = build_test_mail()

    assert content.subject == "Marathon: Testmail"
    assert content.text == "Der Mailversand von Marathon funktioniert.\n\nGesendet von Marathon\n"
    assert "Der Mailversand von Marathon funktioniert." in content.html
    assert "Gesendet von Marathon" in content.html
