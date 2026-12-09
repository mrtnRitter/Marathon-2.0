"""Insert default settings and the built-in server worker."""

# IMPORTS
import json

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.server.config import ServerConfig


# FUNC
def seed_defaults(connection: Connection, config: ServerConfig) -> None:
    """Insert database defaults without replacing existing values."""
    legacy_server_address = connection.execute(
        text("SELECT value FROM settings WHERE key = 'folder_dialog.server_address'")
    ).scalar_one_or_none()
    if isinstance(legacy_server_address, str) and legacy_server_address.strip():
        address = legacy_server_address.strip()
        file_servers = [{"name": address, "address": address}]
    else:
        file_servers = [
            {"name": server.name, "address": server.address}
            for server in config.folder_dialog.servers
        ]
    defaults = {
        "folder_dialog.servers": file_servers,
        "proxy.public_url": config.proxy.public_url,
        "proxy.builtin": config.proxy.builtin,
        "proxy.trusted_proxies": list(config.proxy.trusted_proxies),
    }
    for key, value in defaults.items():
        connection.execute(
            text(
                "INSERT INTO settings (key, value) VALUES (:key, CAST(:value AS jsonb)) "
                "ON CONFLICT (key) DO NOTHING"
            ),
            {"key": key, "value": json.dumps(value)},
        )
    connection.execute(
        text(
            "INSERT INTO workers (id, name, status, online, skills, capabilities, client_version) "
            "VALUES (:id, :name, 'ready', false, "
            "COALESCE((SELECT jsonb_agg(id ORDER BY sort_order, id) FROM module_types "
            "WHERE execution = 'worker' OR id = 'watchfolder'), '[]'::jsonb), '[]'::jsonb, '') "
            "ON CONFLICT (id) DO NOTHING"
        ),
        {"id": "server-worker", "name": "Server-Worker"},
    )
