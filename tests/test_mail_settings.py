"""Database-backed mail-method and Microsoft 365 settings tests."""

import pytest
from sqlalchemy import text

from marathon.server.config import MailSettings, Microsoft365Config, SmtpConfig
from marathon.server.db.settings_writes import (
    SettingsValidationError,
    get_mail_method,
    get_mail_settings,
    get_microsoft365_config,
    save_mail_method,
    save_microsoft365_config,
    save_smtp_config,
    set_microsoft365_account,
)


def test_mail_settings_default_to_smtp(db_engine):
    with db_engine.begin() as connection:
        assert get_mail_method(connection) == "smtp"
        assert get_microsoft365_config(connection) == Microsoft365Config()
        assert get_mail_settings(connection) == MailSettings()


def test_mail_method_round_trip_and_validation(db_engine):
    with db_engine.begin() as connection:
        assert save_mail_method(connection, "microsoft365") == "microsoft365"
        assert get_mail_method(connection) == "microsoft365"
        with pytest.raises(SettingsValidationError, match="^Mailversand: Versandart muss smtp oder microsoft365 sein$"):
            save_mail_method(connection, "graph")


@pytest.mark.parametrize(
    ("tenant_id", "client_id", "message"),
    [
        ("not a tenant", "", "Microsoft 365: Tenant-ID ungültig (ID oder Domain, z. B. firma.onmicrosoft.com)"),
        ("", "not-a-guid", "Microsoft 365: Client-ID ungültig (Format 00000000-0000-0000-0000-000000000000)"),
    ],
)
def test_microsoft365_config_validation(db_engine, tenant_id, client_id, message):
    with db_engine.begin() as connection:
        with pytest.raises(SettingsValidationError) as caught:
            save_microsoft365_config(connection, tenant_id=tenant_id, client_id=client_id)
    assert str(caught.value) == message


def test_microsoft365_config_normalizes_and_changed_config_clears_account(db_engine):
    with db_engine.begin() as connection:
        config, changed = save_microsoft365_config(
            connection,
            tenant_id="  FIRMA.ONMICROSOFT.COM ",
            client_id="  12345678-1234-1234-1234-123456789ABC ",
        )
        assert config == Microsoft365Config("firma.onmicrosoft.com", "12345678-1234-1234-1234-123456789abc", "")
        assert changed is True
        connected = set_microsoft365_account(connection, "Admin@Example.Test")
        assert connected.account == "admin@example.test"
        same, changed = save_microsoft365_config(
            connection, tenant_id="FIRMA.ONMICROSOFT.COM", client_id="12345678-1234-1234-1234-123456789abc"
        )
        assert changed is False
        assert same.account == "admin@example.test"
        changed_config, changed = save_microsoft365_config(
            connection, tenant_id="other.onmicrosoft.com", client_id="12345678-1234-1234-1234-123456789abc"
        )
        assert changed is True
        assert changed_config.account == ""


def test_get_mail_settings_uses_both_saved_methods(db_engine):
    smtp = SmtpConfig("smtp.example.test", 587, "", "starttls", "mail@example.test", "Marathon")
    m365 = Microsoft365Config("tenant.onmicrosoft.com", "12345678-1234-1234-1234-123456789abc", "admin@example.test")
    with db_engine.begin() as connection:
        save_smtp_config(
            connection, host=smtp.host, port=smtp.port, username=smtp.username, encryption=smtp.encryption,
            from_address=smtp.from_address, from_name=smtp.from_name,
        )
        save_microsoft365_config(connection, tenant_id=m365.tenant_id, client_id=m365.client_id)
        set_microsoft365_account(connection, m365.account)
        assert get_mail_settings(connection) == MailSettings("smtp", smtp, m365)
        save_mail_method(connection, "microsoft365")
        assert get_mail_settings(connection) == MailSettings("microsoft365", smtp, m365)
        assert get_mail_settings(connection).configured is True


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("mail", {"method": "graph"}, "Einstellung mail ist ungültig"),
        ("mail", [], "Einstellung mail ist ungültig"),
        ("microsoft365", {"tenant_id": "x", "client_id": "", "account": ""}, "Einstellung microsoft365 ist ungültig"),
        ("microsoft365", [], "Einstellung microsoft365 ist ungültig"),
    ],
)
def test_invalid_saved_mail_settings_raise_value_error(db_engine, key, value, message):
    import json

    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES (:key, CAST(:value AS jsonb))"),
            {"key": key, "value": json.dumps(value)},
        )
        with pytest.raises(ValueError, match=f"^{message}$"):
            (get_mail_method(connection) if key == "mail" else get_microsoft365_config(connection))


def test_microsoft365_defaults_for_partial_saved_object(db_engine):
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('microsoft365', '{\"tenant_id\": \"\", \"client_id\": \"\"}')")
        )
        assert get_microsoft365_config(connection) == Microsoft365Config()
