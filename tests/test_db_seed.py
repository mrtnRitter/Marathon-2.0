import json

from sqlalchemy import text

from marathon.server.config import load_server_config


def _server_config(tmp_path, servers='[{ name = "Filer", address = "10.0.77.11" }]'):
    config_file = tmp_path / "marathon.toml"
    config_file.write_text(
        f'[folder_dialog]\nservers = {servers}\n\n[server_worker]\n'
        '[proxy]\npublic_url = "https://seed-host"\nbuiltin = false\ntrusted_proxies = ["10.0.0.1"]\n',
        encoding="utf-8",
    )
    return load_server_config(config_file)


def test_seed_defaults_inserts_servers_and_proxy_once(db_engine, tmp_path):
    from marathon.server.db.seed import seed_defaults

    config = _server_config(tmp_path)
    with db_engine.begin() as connection:
        seed_defaults(connection, config)
        seed_defaults(connection, config)
        settings = connection.execute(
            text("SELECT key, value, updated_at FROM settings WHERE key = 'folder_dialog.servers'")
        ).mappings().all()
        legacy_count = connection.execute(
            text("SELECT count(*) FROM settings WHERE key = 'folder_dialog.server_address'")
        ).scalar_one()
        proxy = connection.execute(
            text("SELECT key, value FROM settings WHERE key LIKE 'proxy.%' ORDER BY key")
        ).mappings().all()
        worker = connection.execute(
            text("SELECT name, status, online, skills, capabilities, client_version FROM workers WHERE id = 'server-worker'")
        ).mappings().one()
        worker_count = connection.execute(
            text("SELECT count(*) FROM workers WHERE id = 'server-worker'")
        ).scalar_one()

    assert len(settings) == 1
    assert settings[0]["value"] == [{"name": "Filer", "address": "10.0.77.11"}]
    assert settings[0]["updated_at"] is not None
    assert legacy_count == 0
    assert {row["key"]: row["value"] for row in proxy} == {
        "proxy.public_url": "https://seed-host",
        "proxy.builtin": False,
        "proxy.trusted_proxies": ["10.0.0.1"],
    }
    assert len(proxy) == 3
    assert worker_count == 1
    assert worker == {
        "name": "Server-Worker",
        "status": "ready",
        "online": False,
        "skills": [],
        "capabilities": [],
        "client_version": "",
    }


def test_seed_defaults_uses_legacy_address_and_preserves_existing_values(db_engine, tmp_path):
    from marathon.server.db.seed import seed_defaults

    config = _server_config(tmp_path)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('folder_dialog.server_address', CAST(:value AS jsonb))"),
            {"value": json.dumps("  existing  ")},
        )
        connection.execute(text("INSERT INTO settings (key, value) VALUES ('proxy.public_url', '\"https://existing\"'::jsonb)"))
        connection.execute(
            text("INSERT INTO workers (id, name, status, skills) VALUES ('server-worker', 'Existing', 'stopped', '[\"move_file\"]'::jsonb)")
        )
        seed_defaults(connection, config)
        legacy = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.server_address'")
        ).scalar_one()
        servers = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.servers'")
        ).scalar_one()
        proxy_url = connection.execute(
            text("SELECT value FROM settings WHERE key = 'proxy.public_url'")
        ).scalar_one()
        worker = connection.execute(
            text("SELECT name, status, skills FROM workers WHERE id = 'server-worker'")
        ).mappings().one()

    assert legacy == "  existing  "
    assert servers == [{"name": "existing", "address": "existing"}]
    assert proxy_url == "https://existing"
    assert worker == {"name": "Existing", "status": "stopped", "skills": ["move_file"]}


def test_seed_defaults_preserves_existing_server_list(db_engine, tmp_path):
    from marathon.server.db.seed import seed_defaults

    config = _server_config(tmp_path)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('folder_dialog.servers', '[{\"name\":\"Saved\",\"address\":\"saved-host\"}]'::jsonb)")
        )
        seed_defaults(connection, config)
        servers = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.servers'")
        ).scalar_one()

    assert servers == [{"name": "Saved", "address": "saved-host"}]


def test_seed_defaults_falls_back_to_config_for_blank_legacy_address(db_engine, tmp_path):
    from marathon.server.db.seed import seed_defaults

    config = _server_config(tmp_path)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value) VALUES ('folder_dialog.server_address', :value)"),
            {"value": json.dumps("   ")},
        )
        seed_defaults(connection, config)
        servers = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.servers'")
        ).scalar_one()

    assert servers == [{"name": "Filer", "address": "10.0.77.11"}]


def test_seed_skips_auth_and_smtp(db_engine):
    from marathon.server.config import ServerConfig
    from marathon.server.db.seed import seed_defaults

    with db_engine.begin() as connection:
        seed_defaults(connection, ServerConfig())
        auth_or_smtp_settings = connection.execute(
            text("SELECT count(*) FROM settings WHERE key IN ('smtp', 'auth.allowed_domains')")
        ).scalar_one()
        legacy_setting_count = connection.execute(
            text("SELECT count(*) FROM settings WHERE key = 'folder_dialog.server_address'")
        ).scalar_one()
        user_count = connection.execute(text("SELECT count(*) FROM users")).scalar_one()
        worker_skills = connection.execute(text("SELECT skills FROM workers WHERE id = 'server-worker'")).scalar_one()

    assert auth_or_smtp_settings == 0
    assert legacy_setting_count == 0
    assert user_count == 0
    assert worker_skills == []


def test_seed_worker_skills_follow_catalog_order(db_engine):
    from marathon.server.config import ServerConfig
    from marathon.server.db.seed import seed_defaults

    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO module_types "
            "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution) VALUES "
            "('later', 'Later', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 2, 'worker'), "
            "('watchfolder', 'Watch', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 1, 'none'), "
            "('engine-only', 'Engine', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 0, 'engine'), "
            "('earlier', 'Earlier', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 2, 'worker')"
        ))
        seed_defaults(connection, ServerConfig())
        skills = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()

    assert skills == ["watchfolder", "earlier", "later"]
