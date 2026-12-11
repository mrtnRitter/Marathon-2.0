"""Prod-client settings and API contract tests."""

import json
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from auth_helpers import sign_in
from marathon.server import config as server_config
from marathon.server import prod_client_settings
from marathon.server.app import create_app
from marathon.server.auth.sessions import AuthUser


API_PATH = "/api/v1/prod-client"


@pytest.fixture
def prod_client_app(db_engine, tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    config_file = config_dir / "marathon.toml"
    config_file.write_text('[instance]\nrole = "dev"\n', encoding="utf-8")
    app = create_app(engine=db_engine, instance_role="dev")
    app.state.config_file = config_file
    sign_in(app)
    return app, config_file


def test_replace_prod_client_block_preserves_other_tables_and_comments():
    source = (
        "# header comment\n"
        "[before]\n"
        'value = "unchanged" # keep this comment\n'
        "\n"
        "[prod_client]\n"
        'public_url = "https://old.example.test"\n'
        "# replace this section comment\n"
        'root_ca_file = "old.crt"\n'
        "\n"
        "[after]\n"
        'value = "also unchanged" # keep\n'
    )

    result = prod_client_settings.replace_prod_client_block(
        source, "https://new.example.test", "new.crt"
    )

    assert result == (
        "# header comment\n"
        "[before]\n"
        'value = "unchanged" # keep this comment\n'
        "\n"
        "[prod_client]\n"
        'public_url = "https://new.example.test"\n'
        'root_ca_file = "new.crt"\n'
        "[after]\n"
        'value = "also unchanged" # keep\n'
    )


def test_replace_prod_client_block_appends_and_escapes_toml_strings():
    path_value = 'certs\\root "prod".crt'
    result = prod_client_settings.replace_prod_client_block(
        "[existing]\nvalue = 1\n\n\n", "", path_value
    )

    assert result == (
        "[existing]\nvalue = 1\n\n\n"
        "[prod_client]\n"
        'public_url = ""\n'
        f"root_ca_file = {json.dumps(path_value, ensure_ascii=False)}\n"
    )
    assert tomllib.loads(result)["prod_client"] == {
        "public_url": "",
        "root_ca_file": path_value,
    }


def test_validate_prod_client_normalizes_and_rejects_invalid_inputs(tmp_path):
    assert prod_client_settings.validate_prod_client(
        {"public_url": " https://Example.test:443 ", "root_ca_file": "  "}, tmp_path
    ) == {"public_url": "https://example.test", "root_ca_file": ""}

    with pytest.raises(ValueError, match="Ungültige Angaben"):
        prod_client_settings.validate_prod_client(
            {"public_url": "", "root_ca_file": "", "extra": "no"}, tmp_path
        )

    with pytest.raises(ValueError, match=server_config.public_url_error):
        prod_client_settings.validate_prod_client(
            {"public_url": "http://invalid.test/path", "root_ca_file": ""}, tmp_path
        )

    with pytest.raises(ValueError, match="Stammzertifikat für Prod fehlt: missing.crt"):
        prod_client_settings.validate_prod_client(
            {"public_url": "", "root_ca_file": "missing.crt"}, tmp_path
        )


def test_prod_client_api_requires_admin_and_dev_role(prod_client_app):
    app, _ = prod_client_app
    sign_in(app, AuthUser("test-user", "user@test.local", "Test User", "user", "session"))
    with TestClient(app) as client:
        assert client.get(API_PATH).status_code == 403
        assert client.put(API_PATH, json={"public_url": "", "root_ca_file": ""}).status_code == 403

    sign_in(app)
    app.state.instance_role = "prod"
    with TestClient(app) as client:
        for response in (
            client.get(API_PATH),
            client.put(API_PATH, json={"public_url": "", "root_ca_file": ""}),
        ):
            assert response.status_code == 409
            assert response.json() == {"detail": "Nur im Dev-Server verfügbar"}


def test_prod_client_api_reads_writes_and_clears_external_proxy(prod_client_app):
    app, config_file = prod_client_app
    local_file = server_config.local_config_file(config_file)
    local_file.write_text(
        '[prod_client]\npublic_url = "https://old.example.test"\nroot_ca_file = "old.crt"\n',
        encoding="utf-8",
    )

    with TestClient(app) as client:
        fetched = client.get(API_PATH)
        assert fetched.status_code == 200
        assert fetched.json() == {
            "public_url": "https://old.example.test",
            "root_ca_file": "old.crt",
        }

        changed = client.put(
            API_PATH,
            json={"public_url": " https://New.example.test ", "root_ca_file": ""},
        )

    expected = {"public_url": "https://new.example.test", "root_ca_file": ""}
    assert changed.status_code == 200
    assert changed.json() == expected
    assert prod_client_settings.read_prod_client(config_file) == expected
    assert server_config.load_server_config(config_file).prod_client.public_url == expected["public_url"]
    assert server_config.load_server_config(config_file).prod_client.root_ca_file == ""


def test_prod_client_api_validation_errors_leave_local_file_unchanged(prod_client_app):
    app, config_file = prod_client_app
    local_file = server_config.local_config_file(config_file)
    original = '[prod_client]\npublic_url = "https://old.example.test"\nroot_ca_file = ""\n'
    local_file.write_text(original, encoding="utf-8")

    with TestClient(app) as client:
        invalid_url = client.put(
            API_PATH, json={"public_url": "http://bad.test/path", "root_ca_file": ""}
        )
        missing_root = client.put(
            API_PATH, json={"public_url": "", "root_ca_file": "missing.crt"}
        )
        extra_key = client.put(
            API_PATH, json={"public_url": "", "root_ca_file": "", "extra": "x"}
        )

    assert invalid_url.status_code == 422
    assert invalid_url.json() == {"detail": server_config.public_url_error}
    assert missing_root.status_code == 422
    assert missing_root.json() == {
        "detail": "Stammzertifikat für Prod fehlt: missing.crt – in Prod mit marathon root-ca ausgeben"
    }
    assert extra_key.status_code == 422
    assert extra_key.json() == {"detail": "Ungültige Angaben"}
    assert local_file.read_text(encoding="utf-8") == original


def test_prod_client_api_replace_failure_keeps_file_unchanged(prod_client_app, monkeypatch):
    app, config_file = prod_client_app
    local_file = server_config.local_config_file(config_file)
    original = '[unrelated]\nvalue = "keep"\n'
    local_file.write_text(original, encoding="utf-8")

    def fail_replace(source: str | Path, destination: str | Path) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(prod_client_settings.os, "replace", fail_replace)
    with TestClient(app) as client:
        response = client.put(API_PATH, json={"public_url": "", "root_ca_file": ""})

    assert response.status_code == 500
    assert response.json() == {"detail": "Konfiguration konnte nicht gespeichert werden"}
    assert local_file.read_text(encoding="utf-8") == original


def test_prod_client_api_creates_missing_local_file(prod_client_app):
    app, config_file = prod_client_app
    local_file = server_config.local_config_file(config_file)
    assert not local_file.exists()

    with TestClient(app) as client:
        response = client.put(
            API_PATH, json={"public_url": "https://prod.example.test", "root_ca_file": ""}
        )

    assert response.status_code == 200
    assert response.json() == {"public_url": "https://prod.example.test", "root_ca_file": ""}
    assert local_file.is_file()
    assert tomllib.loads(local_file.read_text(encoding="utf-8"))["prod_client"] == response.json()
