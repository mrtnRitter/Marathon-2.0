"""Read and write application settings."""

# IMPORTS
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.common.worker_paths import share_root

from marathon.server.config import (
    MailSettings,
    Microsoft365Config,
    ProxyConfig,
    SmtpConfig,
    _domain_pattern,
    mail_methods,
    smtp_encryptions,
    check_proxy,
    normalize_email,
    normalize_domains,
    normalize_file_servers,
    normalize_public_url,
    normalize_trusted_proxies,
    trusted_proxies_error,
)


# CONFIG
_setting_key = "folder_dialog.servers"
_credentials_setting_key = "folder_dialog.credentials"
_username_pattern = re.compile(r"^(?:[^\\/@\s]+|[^\\/@\s]+\\[^\\/@\s]+|[^\\/@\s]+@[^\\/@\s]+)$")
_proxy_setting_keys = ("proxy.public_url", "proxy.builtin", "proxy.trusted_proxies")
_auth_setting_key = "auth.allowed_domains"
_smtp_setting_key = "smtp"
_mail_setting_key = "mail"
_microsoft365_setting_key = "microsoft365"
_microsoft365_guid_pattern = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_smtp_host_pattern = re.compile(r"^[A-Za-z0-9.-]{1,253}$")


class SettingsValidationError(ValueError):
    """Raised when a setting does not meet its validation contract."""


def get_proxy_config(connection: Connection) -> ProxyConfig:
    """Return the persisted proxy configuration, using defaults for missing keys."""
    rows = connection.execute(
        text("SELECT key, value FROM settings WHERE key IN (:public_url, :builtin, :trusted_proxies)"),
        {
            "public_url": _proxy_setting_keys[0],
            "builtin": _proxy_setting_keys[1],
            "trusted_proxies": _proxy_setting_keys[2],
        },
    ).mappings().all()
    values = {row["key"]: row["value"] for row in rows}
    defaults = ProxyConfig()
    public_url = normalize_public_url(
        values[_proxy_setting_keys[0]] if _proxy_setting_keys[0] in values else defaults.public_url
    )
    builtin = values[_proxy_setting_keys[1]] if _proxy_setting_keys[1] in values else defaults.builtin
    if type(builtin) is not bool:
        raise ValueError("Einstellung proxy.builtin muss true oder false sein")
    trusted_proxies = normalize_trusted_proxies(
        values[_proxy_setting_keys[2]]
        if _proxy_setting_keys[2] in values
        else defaults.trusted_proxies
    )
    return ProxyConfig(public_url, builtin, trusted_proxies)


def get_file_servers(connection: Connection) -> list[dict[str, str]]:
    """Return normalized file-server settings, defaulting to an empty list."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _setting_key}
    ).scalar_one_or_none()
    if value is None:
        return []
    try:
        servers = normalize_file_servers(value)
    except ValueError as error:
        raise ValueError("Einstellung folder_dialog.servers ist ungültig") from error
    return [{"name": server.name, "address": server.address} for server in servers]


def _read_share_credentials(connection: Connection) -> dict[str, dict[str, str]]:
    """Return sanitized stored credentials, retaining usernames without passwords."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _credentials_setting_key}
    ).scalar_one_or_none()
    if not isinstance(value, Mapping):
        return {}

    credentials: dict[str, dict[str, str]] = {}
    for address_key, stored in value.items():
        if not isinstance(address_key, str) or not isinstance(stored, Mapping):
            continue
        username = stored.get("username")
        password = stored.get("password")
        if not isinstance(username, str) or not username:
            continue
        credential = {"username": username}
        if isinstance(password, str) and password:
            credential["password"] = password
        credentials[address_key.casefold()] = credential
    return credentials


def get_share_credentials(connection: Connection) -> dict[str, dict[str, str]]:
    """Return credentials with a saved password, keyed by casefolded server address."""
    return {
        address_key: {"username": credential["username"], "password": credential["password"]}
        for address_key, credential in _read_share_credentials(connection).items()
        if credential.get("password")
    }


def credentials_for_paths(
    connection: Connection, paths: Iterable[str], include_shares: bool = False,
) -> list[dict[str, Any]]:
    """Return UNC server credentials, preserving exact server and share names for mounts."""
    credentials = get_share_credentials(connection)
    addresses = {server["address"].casefold(): server["address"] for server in get_file_servers(connection)}
    result: dict[str, dict[str, Any]] = {}
    seen_shares: set[tuple[str, str]] = set()
    for path in paths:
        root = share_root(path)
        if root is None:
            continue
        address, share = root[2:].split("\\", 1)
        address_key = address.casefold()
        credential = credentials.get(address_key)
        if credential is None:
            continue
        result_key = address if include_shares else address_key
        if result_key not in result:
            server = address if include_shares else addresses.get(address_key, address)
            entry: dict[str, Any] = {"server": server, **credential}
            if include_shares:
                entry["shares"] = []
            result[result_key] = entry
        if include_shares:
            share_key = (address, share)
            if share_key not in seen_shares:
                seen_shares.add(share_key)
                result[result_key]["shares"].append(share)
    return list(result.values())


def get_settings(connection: Connection) -> dict:
    """Return folder-dialog, proxy, and authentication settings without passwords."""
    file_servers = get_file_servers(connection)
    credentials = _read_share_credentials(connection)
    for server in file_servers:
        credential = credentials.get(server["address"].casefold(), {})
        server["username"] = credential.get("username", "")
        server["has_password"] = bool(credential.get("password"))
    proxy = get_proxy_config(connection)
    allowed_domains = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _auth_setting_key}
    ).scalar_one_or_none()
    return {
        "folder_dialog": {"servers": file_servers},
        "proxy": {
            "public_url": proxy.public_url,
            "builtin": proxy.builtin,
            "trusted_proxies": list(proxy.trusted_proxies),
        },
        "auth": {"allowed_domains": allowed_domains or []},
    }


def _prepare_share_credentials(
    connection: Connection,
    raw_servers: Sequence[Mapping[str, object]],
    file_servers: Sequence[object],
) -> tuple[dict[str, dict[str, str]], set[str]]:
    previous = _read_share_credentials(connection)
    active_keys = {server.address.casefold() for server in file_servers}
    credentials = {key: dict(value) for key, value in previous.items() if key in active_keys}
    raw_by_key = {
        str(server.get("address", "")).strip().casefold(): server
        for server in raw_servers
        if isinstance(server.get("address"), str)
    }

    for server in file_servers:
        address_key = server.address.casefold()
        raw = raw_by_key.get(address_key, {})
        previous_credential = credentials.get(address_key, {})
        raw_username = raw.get("username")
        username_supplied = "username" in raw and raw_username is not None
        username = raw_username.strip() if username_supplied and isinstance(raw_username, str) else previous_credential.get("username", "")
        if username_supplied and not isinstance(raw_username, str):
            raise SettingsValidationError(f"Dateiserver {server.name}: Benutzername ungültig")
        if username and (len(username) > 256 or not _username_pattern.fullmatch(username)):
            raise SettingsValidationError(f"Dateiserver {server.name}: Benutzername ungültig")

        raw_password = raw.get("password")
        password_supplied = "password" in raw and raw_password is not None
        if password_supplied and not isinstance(raw_password, str):
            raise SettingsValidationError(f"Dateiserver {server.name}: Passwort zu lang")
        if password_supplied and len(raw_password) > 256:
            raise SettingsValidationError(f"Dateiserver {server.name}: Passwort zu lang")
        if password_supplied and raw_password and not username:
            raise SettingsValidationError(f"Dateiserver {server.name}: Benutzername fehlt")
        if not username:
            credentials.pop(address_key, None)
            continue

        credential = {"username": username}
        if password_supplied:
            if raw_password:
                credential["password"] = raw_password
        elif previous_credential.get("password"):
            credential["password"] = previous_credential["password"]
        credentials[address_key] = credential

    changed = {
        address_key
        for address_key in previous.keys() | credentials.keys()
        if previous.get(address_key) != credentials.get(address_key)
    }
    return credentials, changed


def save_settings(
    connection: Connection,
    servers: Sequence[Mapping[str, object]],
    *,
    public_url: str,
    builtin: bool,
    trusted_proxies: Sequence[str],
    allowed_domains: Sequence[str] = (),
) -> dict:
    """Validate and upsert file-server, proxy, authentication, and credential settings."""
    raw_servers = list(servers)
    try:
        file_servers = normalize_file_servers(raw_servers)
    except (TypeError, ValueError) as error:
        message = (
            str(error)
            if isinstance(error, ValueError)
            else "Dateiserver: Liste von Einträgen mit name und address erwartet"
        )
        raise SettingsValidationError(message) from error
    try:
        public_url = normalize_public_url(public_url)
    except ValueError as error:
        raise SettingsValidationError(str(error)) from error
    try:
        trusted_proxies = normalize_trusted_proxies(list(trusted_proxies))
    except ValueError as error:
        raise SettingsValidationError(str(error)) from error
    try:
        check_proxy(builtin, trusted_proxies)
    except ValueError as error:
        raise SettingsValidationError(str(error)) from error
    try:
        allowed_domains = normalize_domains(list(allowed_domains))
    except ValueError as error:
        raise SettingsValidationError(str(error)) from error

    credentials, changed_credentials = _prepare_share_credentials(connection, raw_servers, file_servers)
    normalized_servers = [
        {"name": server.name, "address": server.address}
        for server in file_servers
    ]
    values = {
        _setting_key: normalized_servers,
        _credentials_setting_key: credentials,
        _proxy_setting_keys[0]: public_url,
        _proxy_setting_keys[1]: builtin,
        _proxy_setting_keys[2]: list(trusted_proxies),
        _auth_setting_key: list(allowed_domains),
    }
    statement = text(
        "INSERT INTO settings (key, value) VALUES (:key, :value) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
    ).bindparams(bindparam("value", type_=JSONB))
    for key, value in values.items():
        connection.execute(statement, {"key": key, "value": value})

    for address_key in changed_credentials:
        prefix = f"\\\\{address_key}\\"
        connection.execute(
            text(
                "DELETE FROM worker_share_reachability "
                "WHERE left(share_key, length(:prefix)) = :prefix"
            ),
            {"prefix": prefix},
        )

    return get_settings(connection)


def get_smtp_config(connection: Connection) -> SmtpConfig:
    """Return the persisted SMTP configuration, using defaults when unset."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _smtp_setting_key}
    ).scalar_one_or_none()
    defaults = SmtpConfig()
    if value is None:
        return defaults
    if not isinstance(value, dict):
        raise ValueError("Einstellung smtp ist ungültig")
    if "encryption" in value:
        encryption = value["encryption"]
        if not isinstance(encryption, str) or encryption not in smtp_encryptions:
            raise ValueError("Einstellung smtp ist ungültig")
    else:
        use_tls = value.get("use_tls", True)
        if type(use_tls) is not bool:
            raise ValueError("Einstellung smtp ist ungültig")
        encryption = "starttls" if use_tls else "none"
    config = SmtpConfig(
        host=value.get("host", defaults.host),
        port=value.get("port", defaults.port),
        username=value.get("username", defaults.username),
        encryption=encryption,
        from_address=value.get("from_address", defaults.from_address),
        from_name=value.get("from_name", defaults.from_name),
    )
    if (
        not isinstance(config.host, str)
        or type(config.port) is not int
        or not isinstance(config.username, str)
        or not isinstance(config.from_address, str)
        or not isinstance(config.from_name, str)
    ):
        raise ValueError("Einstellung smtp ist ungültig")
    return config


def save_smtp_config(
    connection: Connection,
    *,
    host: str,
    port: int,
    username: str,
    encryption: str,
    from_address: str,
    from_name: str,
) -> SmtpConfig:
    """Validate and persist SMTP settings without storing the password."""
    host = host.strip()
    username = username.strip()
    from_address = from_address.strip()
    from_name = from_name.strip()
    if encryption not in smtp_encryptions:
        raise SettingsValidationError("Mailversand: Verschlüsselung muss none, starttls oder tls sein")
    if host and not _smtp_host_pattern.fullmatch(host):
        raise SettingsValidationError(
            "Mailversand: Server nur als Rechnername oder IP-Adresse, z. B. smtp.office365.com"
        )
    if type(port) is not int or not 1 <= port <= 65535:
        raise SettingsValidationError("Mailversand: Port muss zwischen 1 und 65535 liegen")
    if host and not from_address:
        raise SettingsValidationError("Mailversand: Absenderadresse fehlt")
    if from_address:
        try:
            from_address = normalize_email(from_address)
        except ValueError as error:
            raise SettingsValidationError("Mailversand: Absenderadresse ungültig") from error
    if len(from_name) > 100:
        raise SettingsValidationError("Mailversand: Absendername ist zu lang (max. 100 Zeichen)")
    config = SmtpConfig(host, port, username, encryption, from_address, from_name)
    statement = text(
        "INSERT INTO settings (key, value) VALUES (:key, :value) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
    ).bindparams(bindparam("value", type_=JSONB))
    connection.execute(
        statement,
        {
            "key": _smtp_setting_key,
            "value": {
                "host": config.host,
                "port": config.port,
                "username": config.username,
                "encryption": config.encryption,
                "from_address": config.from_address,
                "from_name": config.from_name,
            },
        },
    )
    return config



def _upsert_json_setting(connection: Connection, key: str, value: dict[str, str]) -> None:
    statement = text(
        "INSERT INTO settings (key, value) VALUES (:key, :value) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()"
    ).bindparams(bindparam("value", type_=JSONB))
    connection.execute(statement, {"key": key, "value": value})


def get_mail_method(connection: Connection) -> str:
    """Return the saved mail delivery method, defaulting to SMTP."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _mail_setting_key}
    ).scalar_one_or_none()
    if value is None:
        return "smtp"
    if not isinstance(value, dict) or value.get("method") not in mail_methods:
        raise ValueError("Einstellung mail ist ungültig")
    return value["method"]


def save_mail_method(connection: Connection, method: str) -> str:
    """Validate and save the selected mail delivery method."""
    if not isinstance(method, str) or method not in mail_methods:
        raise SettingsValidationError("Mailversand: Versandart muss smtp oder microsoft365 sein")
    _upsert_json_setting(connection, _mail_setting_key, {"method": method})
    return method


def _normalized_microsoft365_ids(tenant_id: object, client_id: object) -> tuple[str, str]:
    if not isinstance(tenant_id, str):
        raise SettingsValidationError("Microsoft 365: Tenant-ID ungültig (ID oder Domain, z. B. firma.onmicrosoft.com)")
    if not isinstance(client_id, str):
        raise SettingsValidationError("Microsoft 365: Client-ID ungültig (Format 00000000-0000-0000-0000-000000000000)")
    tenant_id = tenant_id.strip().casefold()
    client_id = client_id.strip().casefold()
    if tenant_id and not (_microsoft365_guid_pattern.fullmatch(tenant_id) or _domain_pattern.fullmatch(tenant_id)):
        raise SettingsValidationError("Microsoft 365: Tenant-ID ungültig (ID oder Domain, z. B. firma.onmicrosoft.com)")
    if client_id and not _microsoft365_guid_pattern.fullmatch(client_id):
        raise SettingsValidationError("Microsoft 365: Client-ID ungültig (Format 00000000-0000-0000-0000-000000000000)")
    return tenant_id, client_id


def get_microsoft365_config(connection: Connection) -> Microsoft365Config:
    """Return the saved Microsoft 365 identifiers and account."""
    value = connection.execute(
        text("SELECT value FROM settings WHERE key = :key"), {"key": _microsoft365_setting_key}
    ).scalar_one_or_none()
    if value is None:
        return Microsoft365Config()
    try:
        if not isinstance(value, dict):
            raise ValueError
        tenant_id, client_id = _normalized_microsoft365_ids(value.get("tenant_id", ""), value.get("client_id", ""))
        account = value.get("account", "")
        if not isinstance(account, str):
            raise ValueError
        return Microsoft365Config(tenant_id, client_id, account.strip().casefold())
    except (SettingsValidationError, ValueError, TypeError) as error:
        raise ValueError("Einstellung microsoft365 ist ungültig") from error


def save_microsoft365_config(
    connection: Connection, *, tenant_id: str, client_id: str,
) -> tuple[Microsoft365Config, bool]:
    """Validate and save Microsoft 365 IDs, clearing the account if they changed."""
    tenant_id, client_id = _normalized_microsoft365_ids(tenant_id, client_id)
    previous = get_microsoft365_config(connection)
    changed = tenant_id != previous.tenant_id or client_id != previous.client_id
    account = "" if changed else previous.account
    config = Microsoft365Config(tenant_id, client_id, account)
    _upsert_json_setting(connection, _microsoft365_setting_key, {
        "tenant_id": config.tenant_id, "client_id": config.client_id, "account": config.account,
    })
    return config, changed


def set_microsoft365_account(connection: Connection, account: str) -> Microsoft365Config:
    """Save the normalized account for the existing Microsoft 365 configuration."""
    config = get_microsoft365_config(connection)
    config = Microsoft365Config(config.tenant_id, config.client_id, account.strip().casefold())
    _upsert_json_setting(connection, _microsoft365_setting_key, {
        "tenant_id": config.tenant_id, "client_id": config.client_id, "account": config.account,
    })
    return config


def get_mail_settings(connection: Connection) -> MailSettings:
    """Return the selected mail method and both saved transport configurations."""
    return MailSettings(get_mail_method(connection), get_smtp_config(connection), get_microsoft365_config(connection))
