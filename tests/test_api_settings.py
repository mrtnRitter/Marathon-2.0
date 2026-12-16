"""Settings API integration tests."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from auth_helpers import sign_in
from sqlalchemy import text

from marathon.server.app import create_app
from marathon.server.config import (
    ProxyConfig,
    domains_error,
    public_url_error,
    trusted_proxies_error,
    trusted_proxies_required_error,
)
from records import insert_records


fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
default_proxy = {"public_url": "https://localhost", "builtin": True, "trusted_proxies": []}


@pytest.fixture
def api_client(db_engine, tmp_path):
    """Insert baseline records and provide an API client."""
    insert_records(db_engine, fixed_now)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    _test_app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(_test_app)
    with TestClient(_test_app) as client:
        yield client


def settings(servers=None, proxy=None, auth=None):
    file_servers = [] if servers is None else [
        {**server, "username": server.get("username", ""), "has_password": server.get("has_password", False)}
        for server in servers
    ]
    return {
        "folder_dialog": {"servers": file_servers},
        "proxy": default_proxy if proxy is None else proxy,
        "auth": {"allowed_domains": []} if auth is None else auth,
    }


def put_settings(api_client, servers=None, proxy=None, allowed_domains=None):
    return api_client.put(
        "/api/v1/settings",
        json={
            "folder_dialog": {"servers": [] if servers is None else servers},
            "proxy": default_proxy if proxy is None else proxy,
            "auth": {"allowed_domains": [] if allowed_domains is None else allowed_domains},
        },
    )

def test_get_settings_without_row_returns_empty_servers(api_client):
    response = api_client.get("/api/v1/settings")

    assert response.status_code == 200
    assert response.json() == settings()


def test_settings_auth_default(api_client):
    response = api_client.get("/api/v1/settings")

    assert response.status_code == 200
    assert response.json()["auth"]["allowed_domains"] == []


def test_settings_auth_roundtrip(api_client):
    response = put_settings(
        api_client,
        allowed_domains=[" @Looks.Film ", "looks.film", "berlin.looks.film", ""],
    )
    expected = ["looks.film", "berlin.looks.film"]

    assert response.status_code == 200
    assert response.json()["auth"]["allowed_domains"] == expected
    assert api_client.get("/api/v1/settings").json()["auth"]["allowed_domains"] == expected


def test_settings_auth_invalid_domain(api_client):
    put_settings(api_client, [{"name": "host-1", "address": "host-1"}])
    before = api_client.get("/api/v1/settings").json()

    response = put_settings(
        api_client,
        [{"name": "changed", "address": "changed"}],
        proxy={
            "public_url": "https://changed-host",
            "builtin": True,
            "trusted_proxies": [],
        },
        allowed_domains=["looks"],
    )

    assert response.status_code == 422
    assert response.json() == {"detail": domains_error}
    assert api_client.get("/api/v1/settings").json() == before


def test_settings_auth_missing_section(api_client):
    response = api_client.put(
        "/api/v1/settings",
        json={"folder_dialog": {"servers": []}, "proxy": default_proxy},
    )

    assert response.status_code == 422


def test_put_settings_trims_and_persists_servers(api_client, db_engine):
    response = put_settings(
        api_client,
        [
            {"name": " Filer ", "address": " 10.0.77.11 "},
            {"name": "Backup", "address": "backup-host"},
        ],
    )

    expected = settings([
        {"name": "Filer", "address": "10.0.77.11"},
        {"name": "Backup", "address": "backup-host"},
    ])
    assert response.status_code == 200
    assert response.json() == expected
    assert api_client.get("/api/v1/settings").json() == expected
    with db_engine.connect() as connection:
        row = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.servers'")
        ).scalar_one()
    assert row == [{"name": "Filer", "address": "10.0.77.11"}, {"name": "Backup", "address": "backup-host"}]


def test_put_empty_servers(api_client):
    response = put_settings(api_client)

    assert response.status_code == 200
    assert response.json() == settings()


@pytest.mark.parametrize(
    ("servers", "error"),
    [
        ([{"name": "Filer", "address": "\\server"}], "Dateiserver Filer: nur Rechnername oder IP-Adresse, z. B. 192.168.1.10"),
        ([{"name": " ", "address": "host"}], "Dateiserver: Name fehlt"),
        ([{"name": "Filer", "address": "host"}, {"name": " filer ", "address": "host"}], "Dateiserver: Name doppelt: filer"),
    ],
)
def test_invalid_servers_are_rejected_without_changing_settings(api_client, servers, error):
    saved_servers = [{"name": "Existing", "address": "existing-host"}]
    put_settings(api_client, saved_servers)
    before = api_client.get("/api/v1/settings").json()

    response = put_settings(
        api_client,
        servers,
        proxy={"public_url": "https://changed-host", "builtin": True, "trusted_proxies": []},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": error}
    assert api_client.get("/api/v1/settings").json() == before

def test_put_settings_leaves_legacy_row_untouched(api_client, db_engine):
    old_updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO settings (key, value, updated_at) VALUES ('folder_dialog.server_address', '\"legacy\"'::jsonb, :updated_at)"),
            {"updated_at": old_updated_at},
        )

    response = put_settings(api_client, [{"name": "Filer", "address": "host-1"}])

    assert response.status_code == 200
    with db_engine.connect() as connection:
        row = connection.execute(
            text("SELECT value, updated_at FROM settings WHERE key = 'folder_dialog.server_address'")
        ).mappings().one()
    assert row["value"] == "legacy"
    assert row["updated_at"] == old_updated_at

def test_put_proxy_normalizes_and_persists(api_client, db_engine):
    response = put_settings(
        api_client,
        proxy={
            "public_url": " HTTPS://Laptop-Martin-R/ ",
            "builtin": False,
            "trusted_proxies": [" 10.0.77.20 ", "10.0.77.20"],
        },
    )
    expected_proxy = {
        "public_url": "https://laptop-martin-r",
        "builtin": False,
        "trusted_proxies": ["10.0.77.20"],
    }

    assert response.status_code == 200
    assert response.json()["proxy"] == expected_proxy
    assert api_client.get("/api/v1/settings").json()["proxy"] == expected_proxy
    with db_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT key, value FROM settings WHERE key LIKE 'proxy.%' ORDER BY key")
        ).mappings().all()
    assert {row["key"]: row["value"] for row in rows} == {
        "proxy.public_url": "https://laptop-martin-r",
        "proxy.builtin": False,
        "proxy.trusted_proxies": ["10.0.77.20"],
    }


@pytest.mark.parametrize(
    ("proxy", "error"),
    [
        ({"public_url": "http://x", "builtin": True, "trusted_proxies": []}, public_url_error),
        ({"public_url": "https://host", "builtin": True, "trusted_proxies": ["host"]}, trusted_proxies_error),
        ({"public_url": "https://host", "builtin": False, "trusted_proxies": []}, trusted_proxies_required_error),
    ],
)
def test_put_invalid_proxy_rejected_without_changes(api_client, proxy, error):
    put_settings(api_client, [{"name": "host-1", "address": "host-1"}])
    before = api_client.get("/api/v1/settings").json()

    response = put_settings(api_client, [{"name": "changed", "address": "changed"}], proxy)

    assert response.status_code == 422
    assert response.json() == {"detail": error}
    assert api_client.get("/api/v1/settings").json() == before


def test_put_without_proxy_section_is_rejected(api_client):
    before = api_client.get("/api/v1/settings").json()

    response = api_client.put("/api/v1/settings", json={"folder_dialog": {"servers": []}})

    assert response.status_code == 422
    assert api_client.get("/api/v1/settings").json() == before


def test_put_builtin_must_be_boolean(api_client):
    response = put_settings(
        api_client,
        proxy={"public_url": "https://host", "builtin": "yes", "trusted_proxies": []},
    )

    assert response.status_code == 422


def test_get_proxy_config(db_engine):
    from marathon.server.db.settings_writes import get_proxy_config, save_settings

    with db_engine.begin() as connection:
        assert get_proxy_config(connection) == ProxyConfig()
        assert save_settings(
            connection,
            [],
            public_url="https://laptop-martin-r",
            builtin=False,
            trusted_proxies=["10.0.77.20"],
            allowed_domains=[],
        )["proxy"] == {
            "public_url": "https://laptop-martin-r",
            "builtin": False,
            "trusted_proxies": ["10.0.77.20"],
        }
        assert get_proxy_config(connection) == ProxyConfig(
            "https://laptop-martin-r", False, ("10.0.77.20",)
        )


# FILE SERVER CREDENTIALS

def test_file_server_credentials_are_stored_but_never_returned(api_client, db_engine, caplog):
    response = put_settings(api_client, [{
        "name": "Server", "address": "srv", "username": " DOMAIN\alice ", "password": "secret-value",
    }])

    expected_server = {"name": "Server", "address": "srv", "username": "DOMAIN\alice", "has_password": True}
    assert response.status_code == 200
    assert response.json()["folder_dialog"]["servers"] == [expected_server]
    assert "secret-value" not in response.text
    saved = api_client.get("/api/v1/settings")
    assert saved.status_code == 200
    assert saved.json()["folder_dialog"]["servers"] == [expected_server]
    assert "secret-value" not in saved.text
    assert "secret-value" not in caplog.text

    with db_engine.connect() as connection:
        credentials = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.credentials'")
        ).scalar_one()
    assert credentials == {"srv": {"username": "DOMAIN\alice", "password": "secret-value"}}

    omitted = put_settings(api_client, [{"name": "Server", "address": "srv", "username": "DOMAIN\bob"}])
    assert omitted.status_code == 200
    assert omitted.json()["folder_dialog"]["servers"][0]["has_password"] is True
    unchanged = put_settings(api_client, [{
        "name": "Server", "address": "srv", "username": "DOMAIN\bob", "password": None,
    }])
    assert unchanged.status_code == 200
    assert unchanged.json()["folder_dialog"]["servers"][0]["username"] == "DOMAIN\bob"

    cleared = put_settings(api_client, [{
        "name": "Server", "address": "srv", "username": "DOMAIN\bob", "password": "",
    }])
    assert cleared.status_code == 200
    assert cleared.json()["folder_dialog"]["servers"][0] == {
        "name": "Server", "address": "srv", "username": "DOMAIN\bob", "has_password": False,
    }
    assert "secret-value" not in cleared.text


def test_removed_server_loses_its_credentials(api_client, db_engine):
    put_settings(api_client, [
        {"name": "One", "address": "one", "username": "alice", "password": "one-secret"},
        {"name": "Two", "address": "two", "username": "bob", "password": "two-secret"},
    ])

    response = put_settings(api_client, [{"name": "One", "address": "one"}])

    assert response.status_code == 200
    assert response.json()["folder_dialog"]["servers"] == [
        {"name": "One", "address": "one", "username": "alice", "has_password": True}
    ]
    with db_engine.connect() as connection:
        credentials = connection.execute(
            text("SELECT value FROM settings WHERE key = 'folder_dialog.credentials'")
        ).scalar_one()
    assert credentials == {"one": {"username": "alice", "password": "one-secret"}}


@pytest.mark.parametrize(
    ("server", "error"),
    [
        ({"name": "Filer", "address": "srv", "username": "bad/name"}, "Dateiserver Filer: Benutzername ungültig"),
        ({"name": "Filer", "address": "srv", "username": "x" * 257}, "Dateiserver Filer: Benutzername ungültig"),
        ({"name": "Filer", "address": "srv", "username": "alice", "password": "x" * 257}, "Dateiserver Filer: Passwort zu lang"),
        ({"name": "Filer", "address": "srv", "password": "secret-value"}, "Dateiserver Filer: Benutzername fehlt"),
    ],
)
def test_invalid_file_server_credentials_are_rejected(api_client, server, error):
    response = put_settings(api_client, [server])

    assert response.status_code == 422
    assert response.json() == {"detail": error}
    assert "secret-value" not in response.text


@pytest.mark.parametrize("include_shares", [False, True])
def test_credentials_helpers_select_and_deduplicate_paths(api_client, db_engine, include_shares):
    from marathon.server.db.settings_writes import credentials_for_paths, get_share_credentials

    put_settings(api_client, [
        {"name": "Server", "address": "srv", "username": "alice", "password": "secret-value"},
        {"name": "Other", "address": "other", "username": "bob", "password": "other-secret"},
    ])
    with db_engine.connect() as connection:
        credentials = get_share_credentials(connection)
        paths = [r"\\SRV\Media", r"\\srv\media\a.mxf", r"\\srv\Archive", r"\\unknown\share", "/data/local"]
        if include_shares:
            paths.append(r"\\srv\media\copy.mxf")
        selected = (credentials_for_paths(connection, iter(paths), include_shares=True)
                    if include_shares else credentials_for_paths(connection, iter(paths)))

    assert credentials == {"srv": {"username": "alice", "password": "secret-value"}, "other": {"username": "bob", "password": "other-secret"}}
    expected = {"server": "srv", "username": "alice", "password": "secret-value"}
    if include_shares:
        assert selected == [
            {**expected, "server": "SRV", "shares": ["Media"]},
            {**expected, "shares": ["media", "Archive"]},
        ]
    else:
        assert selected == [expected]


def test_credential_change_clears_only_matching_worker_reachability(api_client, db_engine):
    from datetime import datetime, timezone

    put_settings(api_client, [{"name": "Server", "address": "srv", "username": "alice", "password": "old-secret"}])
    now = datetime.now(timezone.utc)
    with db_engine.begin() as connection:
        worker_id = connection.execute(text("SELECT id FROM workers LIMIT 1")).scalar_one()
        connection.execute(
            text("INSERT INTO worker_share_reachability (worker_id, share_key, reachable, checked_at, expires_at) "
                 "VALUES (:worker_id, :share_key, true, :now, :expires_at)"),
            [
                {"worker_id": worker_id, "share_key": r"\\srv\media", "now": now, "expires_at": now},
                {"worker_id": worker_id, "share_key": r"\\other\media", "now": now, "expires_at": now},
            ],
        )

    response = put_settings(api_client, [{"name": "Server", "address": "srv", "username": "alice", "password": "new-secret"}])

    assert response.status_code == 200
    with db_engine.connect() as connection:
        keys = connection.execute(text("SELECT share_key FROM worker_share_reachability ORDER BY share_key")).scalars().all()
    assert keys == [r"\\other\media"]
