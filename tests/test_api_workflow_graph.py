"""Workflow graph save and validation API tests."""

import pytest
from sqlalchemy import text

from api_workflow_helpers import _insert_module_types, _module, api_client

def test_save_graph_creates_new_version(api_client, db_engine, locked_workflow):
    _insert_module_types(db_engine)
    client, workflow, headers = locked_workflow("Graph")
    graph_body = {
        "base_version": 1,
        "modules": [
            {
                "id": "m1",
                "type_id": "source",
                "name": "Quelle",
                "position": {"x": 10, "y": 20},
                "locked": True,
            },
            {
                "id": "m2",
                "type_id": "step",
                "name": "Schritt",
                "description": "Zeile 1\nZeile 2",
                "position": {"x": 30, "y": 40},
                "settings": {"duration_s": 5},
            },
        ],
        "connections": [
            {
                "source_module_id": "m1",
                "source_output_id": "success",
                "target_module_id": "m2",
            }
        ],
    }
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json=graph_body,
        headers=headers,
    )
    assert saved.status_code == 200
    graph = saved.json()
    assert graph["version"] == 2
    modules = {module["id"]: module for module in graph["modules"]}
    assert modules["m1"]["type_id"] == "source"
    assert modules["m1"]["locked"] is True
    assert modules["m1"]["position"] == {"x": 10.0, "y": 20.0}
    assert modules["m2"]["name"] == "Schritt"
    assert modules["m2"]["description"] == ""
    assert modules["m2"]["settings"] == {"duration_s": 5}
    assert modules["m2"]["position"] == {"x": 30.0, "y": 40.0}
    with db_engine.connect() as connection:
        saved_modules = connection.execute(text(
            "SELECT id, type_id, description, settings, locked FROM workflow_modules "
            "WHERE workflow_id = :id AND version = 2 ORDER BY id"
        ), {"id": workflow["id"]}).mappings().all()
        saved_connections = connection.execute(text(
            "SELECT source_module_id, source_output_id, target_module_id FROM workflow_connections "
            "WHERE workflow_id = :id AND version = 2"
        ), {"id": workflow["id"]}).mappings().all()
    assert [(row["id"], row["type_id"], row["description"]) for row in saved_modules] == [
        ("m1", "source", ""), ("m2", "step", ""),
    ]
    assert [dict(row) for row in saved_connections] == [{
        "source_module_id": "m1", "source_output_id": "success", "target_module_id": "m2",
    }]
    assert [
        {key: item[key] for key in ("source_module_id", "source_output_id", "target_module_id")}
        for item in graph["connections"]
    ] == graph_body["connections"]
    assert api_client.get(f"/api/v1/workflows/{workflow['id']}").json()["version"] == 2
    with db_engine.connect() as connection:
        version_count = connection.execute(
            text("SELECT COUNT(*) FROM workflow_versions WHERE workflow_id = :id"),
            {"id": workflow["id"]},
        ).scalar_one()
    assert version_count == 2

def test_save_graph_roundtrips_priolist_settings(api_client, db_engine, locked_workflow):
    _insert_module_types(db_engine)
    client, workflow, headers = locked_workflow("Prioliste")
    settings = {"entries": [{"name": "Urgent", "metadata": {"rank": 1, "labels": ["hot"]}}]}
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={"base_version": 1, "modules": [{**_module("m-prio", "priolist", name="Prioliste"), "settings": settings}], "connections": []},
        headers=headers,
    )
    assert saved.status_code == 200
    graph = api_client.get(f"/api/v1/workflows/{workflow['id']}/graph")
    assert graph.status_code == 200
    assert graph.json()["modules"][0]["settings"] == settings

def test_save_graph_conflict(api_client, db_engine, locked_workflow):
    client, workflow, headers = locked_workflow("Konflikt")
    body = {"base_version": 1, "modules": [], "connections": []}
    first = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json=body, headers=headers)
    assert first.status_code == 200
    second = client.put(f"/api/v1/workflows/{workflow['id']}/graph", json=body, headers=headers)
    assert second.status_code == 409
    assert second.json()["detail"] == "Workflow wurde zwischenzeitlich geändert. Bitte neu laden."
    with db_engine.connect() as connection:
        current_version = connection.execute(
            text("SELECT current_version FROM workflows WHERE id = :id"),
            {"id": workflow["id"]},
        ).scalar_one()
    assert current_version == 2

@pytest.mark.parametrize(
    ("modules", "connections", "expected_detail"),
    [
        ([_module("bad id", "source")], [], "Ungültige Modul-ID: bad id"),
        (
            [_module("m1", "source"), _module("m1", "step")],
            [],
            "Modul-ID doppelt: m1",
        ),
        ([_module("m1", "missing")], [], "Unbekannter Modultyp: missing"),
        ([_module("m1", "source", "  ")], [], None),
        (
            [_module("m1", "source"), _module("m2")],
            [{"source_module_id": "nope", "source_output_id": "success", "target_module_id": "m2"}],
            "Verbindung zu unbekanntem Modul: nope",
        ),
        (
            [_module("m1", "source")],
            [{"source_module_id": "m1", "source_output_id": "success", "target_module_id": "nope"}],
            "Verbindung zu unbekanntem Modul: nope",
        ),
        (
            [_module("m1", "source")],
            [{"source_module_id": "m1", "source_output_id": "success", "target_module_id": "m1"}],
            "Modul m1 kann nicht mit sich selbst verbunden werden",
        ),
        (
            [_module("m1", "source"), _module("m2")],
            [{"source_module_id": "m1", "source_output_id": "missing", "target_module_id": "m2"}],
            "Unbekannter Ausgang missing an Modul m1",
        ),
        (
            [_module("m1", "source"), _module("m2", "source")],
            [{"source_module_id": "m1", "source_output_id": "success", "target_module_id": "m2"}],
            "Modul m2 hat keinen Eingang",
        ),
        (
            [_module("m1", "source"), _module("m2"), _module("m3")],
            [
                {"source_module_id": "m1", "source_output_id": "success", "target_module_id": "m2"},
                {"source_module_id": "m1", "source_output_id": "success", "target_module_id": "m3"},
            ],
            "Ausgang success an Modul m1 ist mehrfach verbunden",
        ),
    ],
)
def test_save_graph_validation(api_client, db_engine, locked_workflow, modules, connections, expected_detail):
    _insert_module_types(db_engine)
    client, workflow, headers = locked_workflow("Validierung")
    response = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={"base_version": 1, "modules": modules, "connections": connections},
        headers=headers,
    )
    if expected_detail is None:
        assert response.status_code == 200
        assert response.json()["modules"][0]["name"] == "Quelle"
        return
    assert response.status_code == 422
    assert response.json()["detail"] == expected_detail
    with db_engine.connect() as connection:
        current_version = connection.execute(
            text("SELECT current_version FROM workflows WHERE id = :id"),
            {"id": workflow["id"]},
        ).scalar_one()
        version_count = connection.execute(
            text("SELECT COUNT(*) FROM workflow_versions WHERE workflow_id = :id"),
            {"id": workflow["id"]},
        ).scalar_one()
    assert current_version == 1
    assert version_count == 1
