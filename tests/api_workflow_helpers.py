"""Shared fixtures and builders for workflow API tests."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from auth_helpers import sign_in
from marathon.server.app import create_app


def _insert_module_types(db_engine) -> None:
    """Insert valid module types used by graph write tests."""
    module_types = (
        ("source", "Quelle", False, [{"id": "success", "label": "Weiter", "description": ""}], []),
        (
            "step", "Schritt", True,
            [
                {"id": "success", "label": "Weiter", "description": ""},
                {"id": "failure", "label": "Fehler", "description": ""},
            ],
            [{"key": "duration_s", "label": "Dauer", "type": "number", "default": 0}],
        ),
        (
            "priolist", "Prioliste", False,
            [{"id": "list", "label": "Prioliste", "data": True}],
            [{"key": "entries", "label": "Einträge", "type": "priolist", "default": []}],
        ),
    )
    with db_engine.begin() as connection:
        for type_id, name, has_input, outputs, settings in module_types:
            connection.execute(
                text(
                    "INSERT INTO module_types (id, name, category, icon, has_input, outputs, settings) "
                    "VALUES (:id, :name, 'test', 'test', :has_input, CAST(:outputs AS jsonb), CAST(:settings AS jsonb))"
                ),
                {
                    "id": type_id,
                    "name": name,
                    "has_input": has_input,
                    "outputs": json.dumps(outputs),
                    "settings": json.dumps(settings),
                },
            )


def _module(module_id: str, type_id: str = "step", name: str = "Modul") -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": name,
        "position": {"x": 1.5, "y": 2.5},
    }


@pytest.fixture
def api_client(db_engine, tmp_path):
    """Provide a client backed by the isolated test database."""
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, email, display_name, role) VALUES ('test-admin', 'admin@test.local', 'Test Admin', 'admin')"))
    _test_app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(_test_app)
    with TestClient(_test_app) as client:
        yield client
