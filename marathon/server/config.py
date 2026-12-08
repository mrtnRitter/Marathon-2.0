"""Server settings from config/marathon.toml."""

# IMPORTS
import base64
import binascii
import ipaddress
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

# CONFIG
root_dir = Path(__file__).resolve().parents[2]
default_config_file = root_dir / "config" / "marathon.toml"
data_dir = root_dir / ".data"
client_package_dir = data_dir / "client"
pg_dir = root_dir / ".tools" / "postgres"
pg_bin_dir = pg_dir / "bin"
pg_data_dir = data_dir / "postgres"
pg_password_file = data_dir / "postgres.pass"
smtp_password_file = data_dir / "smtp.pass"
pg_log_file = data_dir / "postgres.log"
cert_dir = root_dir / ".cert"
caddy_dir = root_dir / ".tools" / "caddy"
caddy_exe = caddy_dir / ("caddy.exe" if os.name == "nt" else "caddy")
caddy_storage_dir = cert_dir / "caddy"
caddy_root_cert = caddy_storage_dir / "pki" / "authorities" / "local" / "root.crt"
caddyfile_path = cert_dir / "Caddyfile"
caddy_log_file = data_dir / "caddy.log"
public_url_error = "Öffentliche Adresse: nur https://-Adresse ohne Pfad, z. B. https://laptop-martin-r"
trusted_proxies_error = "Proxy-Adressen: nur IP-Adressen, z. B. 10.0.77.20"
trusted_proxies_required_error = "Proxy-Adressen: mindestens eine Adresse eintragen, wenn der mitgelieferte Proxy aus ist"
email_error = "Bitte eine gültige E-Mail-Adresse eingeben"
smtp_encryptions = ("none", "starttls", "tls")
domains_error = "E-Mail-Domains: nur Domains ohne Adresse, z. B. looks.film"
_public_url_host_pattern = re.compile(r"^[a-z0-9.-]{1,253}$")
_database_identifier = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_server_address_pattern = re.compile(r"^[A-Za-z0-9._-]{1,253}$")
_skill_id_pattern = re.compile(r"^[a-z0-9_]{1,64}$")
_domain_pattern = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


# FUNC
def normalize_public_url(value: object) -> str:
    """Validate and canonicalize the public HTTPS origin."""
    if not isinstance(value, str):
        raise ValueError(public_url_error)
    try:
        url = value.strip()
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise ValueError(public_url_error) from error
    if (
        parsed.scheme.casefold() != "https"
        or parsed.username is not None
        or parsed.password is not None
        or host is None
        or not _public_url_host_pattern.fullmatch(host)
        or (port is not None and not 1 <= port <= 65535)
        or parsed.path not in ("", "/")
        or "?" in url
        or "#" in url
    ):
        raise ValueError(public_url_error)
    return f"https://{host}" + (f":{port}" if port is not None and port != 443 else "")


def local_config_file(config_file: Path) -> Path:
    """Return the local override file beside the main configuration file."""
    return config_file.with_name("marathon.local.toml")


def normalize_trusted_keys(values: object) -> tuple[str, ...]:
    """Validate, trim, and stably deduplicate Base64 Ed25519 public keys."""
    if not isinstance(values, (list, tuple)):
        raise ValueError("trusted_keys muss eine Liste sein")
    normalized = []
    for position, value in enumerate(values, start=1):
        if not isinstance(value, str):
            raise ValueError(f"ungültiger Schlüssel an Position {position}")
        key = value.strip()
        try:
            decoded = base64.b64decode(key, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError(f"ungültiger Schlüssel an Position {position}") from error
        if len(decoded) != 32:
            raise ValueError(f"ungültiger Schlüssel an Position {position}")
        if key not in normalized:
            normalized.append(key)
    return tuple(normalized)


def normalize_file_servers(values: object) -> tuple[FileServerConfig, ...]:
    """Validate and normalize the ordered file-server list."""
    list_error = "Dateiserver: Liste von Einträgen mit name und address erwartet"
    if not isinstance(values, list):
        raise ValueError(list_error)
    if len(values) > 20:
        raise ValueError("Dateiserver: höchstens 20 Einträge")

    normalized = []
    names = set()
    for value in values:
        if (
            not isinstance(value, Mapping)
            or not isinstance(value.get("name"), str)
            or not isinstance(value.get("address"), str)
        ):
            raise ValueError(list_error)
        name = value["name"].strip()
        if not name:
            raise ValueError("Dateiserver: Name fehlt")
        if len(name) > 64:
            raise ValueError("Dateiserver: Name zu lang (max. 64 Zeichen)")
        folded_name = name.casefold()
        if folded_name in names:
            raise ValueError(f"Dateiserver: Name doppelt: {name}")
        names.add(folded_name)
        address = value["address"].strip()
        if not _server_address_pattern.fullmatch(address):
            raise ValueError(
                f"Dateiserver {name}: nur Rechnername oder IP-Adresse, z. B. 10.0.77.11"
            )
        normalized.append(FileServerConfig(name, address))
    return tuple(normalized)


def normalize_trusted_proxies(values: object) -> tuple[str, ...]:
    """Validate and deduplicate trusted proxy IP addresses in input order."""
    if not isinstance(values, (list, tuple)):
        raise ValueError(trusted_proxies_error)
    normalized = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError(trusted_proxies_error)
        try:
            address = str(ipaddress.ip_address(value.strip()))
        except ValueError as error:
            raise ValueError(trusted_proxies_error) from error
        if address not in normalized:
            normalized.append(address)
    return tuple(normalized)


def normalize_email(value: object) -> str:
    """Normalize an email address and validate its local part and domain."""
    if not isinstance(value, str):
        raise ValueError(email_error)
    normalized = value.strip().casefold()
    if normalized.count("@") != 1:
        raise ValueError(email_error)
    local, domain = normalized.split("@")
    if (
        not 1 <= len(local) <= 64
        or any(character.isspace() or character == "@" for character in local)
        or not _domain_pattern.fullmatch(domain)
    ):
        raise ValueError(email_error)
    return normalized


def normalize_domains(values: object) -> tuple[str, ...]:
    """Normalize, validate, and stably deduplicate email domains."""
    if not isinstance(values, (list, tuple)):
        raise ValueError(domains_error)
    normalized = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError(domains_error)
        domain = value.strip().casefold().removeprefix("@")
        if not domain:
            continue
        if not _domain_pattern.fullmatch(domain):
            raise ValueError(domains_error)
        if domain not in normalized:
            normalized.append(domain)
    return tuple(normalized)


def check_proxy(builtin: bool, trusted_proxies: tuple[str, ...]) -> None:
    """Require trusted proxy addresses when the built-in proxy is disabled."""
    if not builtin and not trusted_proxies:
        raise ValueError(trusted_proxies_required_error)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class FileServerConfig:
    name: str
    address: str


@dataclass(frozen=True)
class DatabaseConfig:
    host: str = "127.0.0.1"
    port: int = 5433
    name: str = "marathon"
    user: str = "marathon"


@dataclass(frozen=True)
class EngineConfig:
    tick_interval_s: float = 0.5
    poll_timeout_s: float = 25.0
    worker_timeout_s: float = 30.0
    pickup_timeout_s: float = 10.0
    max_attempts: int = 3


@dataclass(frozen=True)
class FolderDialogConfig:
    servers: tuple[FileServerConfig, ...] = ()


@dataclass(frozen=True)
class EditLockConfig:
    ttl_s: int = 120


@dataclass(frozen=True)
class ServerWorkerConfig:
    enabled: bool = True
    skills: tuple[str, ...] = ("copy_file", "move_file", "rename_file", "watchfolder")


@dataclass(frozen=True)
class WorkerClientConfig:
    require_admin_approval: bool = True
    control_session_hours: int = 12


@dataclass(frozen=True)
class ClientBuildConfig:
    sign_command: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProxyConfig:
    public_url: str = "https://localhost"
    builtin: bool = True
    trusted_proxies: tuple[str, ...] = ()


@dataclass(frozen=True)
class AuthConfig:
    session_days: int = 180
    code_ttl_minutes: int = 15


@dataclass(frozen=True)
class SmtpConfig:
    host: str = ""
    port: int = 587
    username: str = ""
    encryption: str = "starttls"
    from_address: str = ""
    from_name: str = "Marathon"

    @property
    def configured(self) -> bool:
        return bool(self.host and self.from_address)


@dataclass(frozen=True)
class InstanceConfig:
    role: str = "dev"


@dataclass(frozen=True)
class PackagesConfig:
    trusted_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProdClientConfig:
    public_url: str = ""
    root_ca_file: str = ""


@dataclass(frozen=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    engine: EngineConfig = field(default_factory=EngineConfig)
    server_worker: ServerWorkerConfig = field(default_factory=ServerWorkerConfig)
    folder_dialog: FolderDialogConfig = field(default_factory=FolderDialogConfig)
    proxy: ProxyConfig = field(default_factory=ProxyConfig)
    worker_client: WorkerClientConfig = field(default_factory=WorkerClientConfig)
    client_build: ClientBuildConfig = field(default_factory=ClientBuildConfig)
    edit_lock: EditLockConfig = field(default_factory=EditLockConfig)
    instance: InstanceConfig = field(default_factory=InstanceConfig)
    packages: PackagesConfig = field(default_factory=PackagesConfig)
    prod_client: ProdClientConfig = field(default_factory=ProdClientConfig)


def _validated_value(
    values: dict,
    section: str,
    key: str,
    default: int | float,
    minimum: int | float,
    maximum: int | float,
    config_file: Path,
    *,
    integer: bool = False,
) -> int | float:
    value = values.get(key, default)
    valid_type = type(value) is int if integer else isinstance(value, (int, float)) and not isinstance(value, bool)
    if not valid_type or not minimum <= value <= maximum:
        if integer:
            message = f"[{section}] {key} in {config_file} muss eine ganze Zahl zwischen {minimum} und {maximum} sein"
        else:
            message = f"[{section}] {key} in {config_file} muss eine Zahl zwischen {minimum:g} und {maximum:g} sein"
        raise ConfigError(message)
    return value if integer else float(value)


def load_server_config(config_file: Path = default_config_file) -> ServerConfig:
    """Read and validate server and database settings from TOML."""
    if not config_file.is_file():
        raise ConfigError(f"Konfigurationsdatei fehlt: {config_file}")
    try:
        main_data = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{config_file} ist kein gültiges TOML: {error}") from error

    local_file = local_config_file(config_file)
    local_data = {}
    if local_file.is_file():
        try:
            local_data = tomllib.loads(local_file.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as error:
            raise ConfigError(f"{local_file} ist kein gültiges TOML: {error}") from error

    data = dict(main_data)
    for key, local_value in local_data.items():
        main_value = main_data.get(key)
        data[key] = {**main_value, **local_value} if isinstance(main_value, dict) and isinstance(local_value, dict) else local_value

    def source_file(section: str, key: str) -> Path:
        if not section:
            return local_file if key in local_data else config_file
        local_section = local_data.get(section)
        if key == section and section in local_data:
            return local_file
        if isinstance(local_section, dict) and key in local_section:
            return local_file
        return config_file

    config = ServerConfig(**{key: data[key] for key in ("host", "port") if key in data})
    if not isinstance(config.host, str) or not config.host:
        raise ConfigError(f"'host' in {source_file('', 'host')} muss ein nicht leerer Text sein")
    if not isinstance(config.port, int) or not 1 <= config.port <= 65535:
        raise ConfigError(f"'port' in {source_file('', 'port')} muss eine Zahl zwischen 1 und 65535 sein")

    database_data = data.get("database", {})
    if not isinstance(database_data, dict):
        raise ConfigError(f"[database] in {source_file('database', 'database')} muss eine Tabelle sein")
    database = DatabaseConfig(
        **{key: database_data[key] for key in ("host", "port", "name", "user") if key in database_data}
    )
    if not isinstance(database.host, str) or not database.host.strip():
        raise ConfigError(f"[database] host in {source_file('database', 'host')} muss ein nicht leerer Text sein")
    if type(database.port) is not int or not 1 <= database.port <= 65535:
        raise ConfigError(f"[database] port in {source_file('database', 'port')} muss eine Zahl zwischen 1 und 65535 sein")
    for key in ("name", "user"):
        if not isinstance(getattr(database, key), str) or not _database_identifier.fullmatch(getattr(database, key)):
            raise ConfigError(
                f"[database] {key} in {source_file('database', key)} muss ein gültiger PostgreSQL-Bezeichner sein"
            )

    engine_data = data.get("engine", {})
    if not isinstance(engine_data, dict):
        raise ConfigError(f"[engine] in {source_file('engine', 'engine')} muss eine Tabelle sein")
    engine = EngineConfig(
        tick_interval_s=_validated_value(
            engine_data, "engine", "tick_interval_s", 0.5, 0.05, 10, source_file("engine", "tick_interval_s")
        ),
        poll_timeout_s=_validated_value(
            engine_data, "engine", "poll_timeout_s", 25.0, 1, 60, source_file("engine", "poll_timeout_s")
        ),
        worker_timeout_s=_validated_value(
            engine_data, "engine", "worker_timeout_s", 30.0, 10, 600, source_file("engine", "worker_timeout_s")
        ),
        pickup_timeout_s=_validated_value(
            engine_data, "engine", "pickup_timeout_s", 10.0, 1, 600, source_file("engine", "pickup_timeout_s")
        ),
        max_attempts=_validated_value(
            engine_data, "engine", "max_attempts", 3, 1, 10, source_file("engine", "max_attempts"), integer=True
        ),
    )

    folder_dialog_data = data.get("folder_dialog", {})
    if not isinstance(folder_dialog_data, dict):
        raise ConfigError(f"[folder_dialog] in {source_file('folder_dialog', 'folder_dialog')} muss eine Tabelle sein")
    server_address = folder_dialog_data.get("server_address", "")
    if not isinstance(server_address, str) or (server_address and not _server_address_pattern.fullmatch(server_address)):
        raise ConfigError(
            f"[folder_dialog] server_address in {source_file('folder_dialog', 'server_address')} muss ein Rechnername oder eine IP-Adresse sein"
        )
    try:
        servers = normalize_file_servers(folder_dialog_data.get("servers", []))
    except ValueError as error:
        raise ConfigError(
            f"[folder_dialog] servers in {source_file('folder_dialog', 'servers')}: {error}"
        ) from error
    if not servers and server_address:
        servers = (FileServerConfig(server_address, server_address),)
    folder_dialog = FolderDialogConfig(servers)

    worker_data = data.get("server_worker", {})
    if not isinstance(worker_data, dict):
        raise ConfigError(f"[server_worker] in {source_file('server_worker', 'server_worker')} muss eine Tabelle sein")
    enabled = worker_data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(
            f"[server_worker] enabled in {source_file('server_worker', 'enabled')} muss true oder false sein"
        )
    skills = worker_data.get("skills", ["copy_file", "move_file", "rename_file", "watchfolder"])
    if (
        not isinstance(skills, list)
        or any(not isinstance(skill, str) or not _skill_id_pattern.fullmatch(skill) for skill in skills)
        or len(set(skills)) != len(skills)
    ):
        raise ConfigError(
            f"[server_worker] skills in {source_file('server_worker', 'skills')} muss eine Liste von Modultyp-IDs ohne Doppelte sein"
        )
    server_worker = ServerWorkerConfig(enabled=enabled, skills=tuple(skills))

    proxy_data = data.get("proxy", {})
    if not isinstance(proxy_data, dict):
        raise ConfigError(f"[proxy] in {source_file('proxy', 'proxy')} muss eine Tabelle sein")
    builtin = proxy_data.get("builtin", True)
    if not isinstance(builtin, bool):
        raise ConfigError(f"[proxy] builtin in {source_file('proxy', 'builtin')} muss true oder false sein")
    try:
        public_url = normalize_public_url(proxy_data.get("public_url", "https://localhost"))
    except ValueError as error:
        raise ConfigError(f"[proxy] public_url in {source_file('proxy', 'public_url')}: {error}") from error
    try:
        trusted_proxies = normalize_trusted_proxies(proxy_data.get("trusted_proxies", []))
    except ValueError as error:
        raise ConfigError(f"[proxy] trusted_proxies in {source_file('proxy', 'trusted_proxies')}: {error}") from error
    try:
        check_proxy(builtin, trusted_proxies)
    except ValueError as error:
        raise ConfigError(f"[proxy] trusted_proxies in {source_file('proxy', 'trusted_proxies')}: {error}") from error
    proxy = ProxyConfig(public_url, builtin, trusted_proxies)

    worker_client_data = data.get("worker_client", {})
    if not isinstance(worker_client_data, dict):
        raise ConfigError(f"[worker_client] in {source_file('worker_client', 'worker_client')} muss eine Tabelle sein")
    require_admin_approval = worker_client_data.get("require_admin_approval", True)
    if not isinstance(require_admin_approval, bool):
        raise ConfigError(
            f"[worker_client] require_admin_approval in {source_file('worker_client', 'require_admin_approval')} muss true oder false sein"
        )
    worker_client = WorkerClientConfig(
        require_admin_approval=require_admin_approval,
        control_session_hours=_validated_value(
            worker_client_data,
            "worker_client",
            "control_session_hours",
            12,
            1,
            168,
            source_file("worker_client", "control_session_hours"),
            integer=True,
        ),
    )

    client_build_data = data.get("client_build", {})
    if not isinstance(client_build_data, dict):
        raise ConfigError(f"[client_build] in {source_file('client_build', 'client_build')} muss eine Tabelle sein")
    sign_command = client_build_data.get("sign_command", [])
    if not isinstance(sign_command, list) or any(
        not isinstance(part, str) or not part for part in sign_command
    ):
        raise ConfigError(
            f"[client_build] sign_command in {source_file('client_build', 'sign_command')} muss eine Liste von Texten sein"
        )
    if sign_command and not any("{file}" in part for part in sign_command):
        raise ConfigError(
            f"[client_build] sign_command in {source_file('client_build', 'sign_command')} braucht den Platzhalter {{file}}"
        )
    client_build = ClientBuildConfig(sign_command=tuple(sign_command))

    edit_lock_data = data.get("edit_lock", {})
    if not isinstance(edit_lock_data, dict):
        raise ConfigError(f"[edit_lock] in {source_file('edit_lock', 'edit_lock')} muss eine Tabelle sein")
    edit_lock = EditLockConfig(
        ttl_s=_validated_value(
            edit_lock_data, "edit_lock", "ttl_s", 120, 30, 3600, source_file("edit_lock", "ttl_s"), integer=True
        )
    )

    instance_data = data.get("instance", {})
    if not isinstance(instance_data, dict):
        raise ConfigError(f"[instance] in {source_file('instance', 'instance')} muss eine Tabelle sein")
    role = instance_data.get("role", "dev")
    if role not in ("dev", "prod"):
        raise ConfigError(
            f'[instance] role in {source_file("instance", "role")} muss "dev" oder "prod" sein'
        )
    instance = InstanceConfig(role=role)

    packages_data = data.get("packages", {})
    if not isinstance(packages_data, dict):
        raise ConfigError(f"[packages] in {source_file('packages', 'packages')} muss eine Tabelle sein")
    trusted_keys = packages_data.get("trusted_keys", [])
    if not isinstance(trusted_keys, list):
        raise ConfigError(
            f"[packages] trusted_keys in {source_file('packages', 'trusted_keys')} muss eine Liste sein"
        )
    try:
        normalized_trusted_keys = normalize_trusted_keys(trusted_keys)
    except ValueError as error:
        raise ConfigError(
            f"[packages] trusted_keys in {source_file('packages', 'trusted_keys')}: {error}"
        ) from error
    packages = PackagesConfig(trusted_keys=normalized_trusted_keys)

    prod_client_data = data.get("prod_client", {})
    if not isinstance(prod_client_data, dict):
        raise ConfigError(f"[prod_client] in {source_file('prod_client', 'prod_client')} muss eine Tabelle sein")
    public_url_value = prod_client_data.get("public_url", "")
    if isinstance(public_url_value, str) and not public_url_value.strip():
        public_url = ""
    else:
        try:
            public_url = normalize_public_url(public_url_value)
        except ValueError as error:
            raise ConfigError(
                f"[prod_client] public_url in {source_file('prod_client', 'public_url')}: {error}"
            ) from error
    root_ca_file_value = prod_client_data.get("root_ca_file", "")
    if not isinstance(root_ca_file_value, str):
        raise ConfigError(
            f"[prod_client] root_ca_file in {source_file('prod_client', 'root_ca_file')} muss ein Text sein"
        )
    prod_client = ProdClientConfig(public_url, root_ca_file_value.strip())

    return ServerConfig(
        config.host,
        config.port,
        database,
        engine,
        server_worker,
        folder_dialog,
        proxy,
        worker_client,
        client_build,
        edit_lock,
        instance,
        packages,
        prod_client,
    )
