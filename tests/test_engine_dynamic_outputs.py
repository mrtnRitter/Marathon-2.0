"""Tests for settings-derived workflow outputs."""

from datetime import datetime, timedelta, timezone
import json

from sqlalchemy import text

from api_workflow_helpers import api_client
from marathon.modules import module_outputs
from marathon.server.db.workflow_writes import create_workflow, save_graph
from marathon.server.engine.flow import load_graph, route_asset


NOW = datetime(2025, 3, 4, 12, 0, tzinfo=timezone.utc)


def _module(module_id: str, type_id: str, settings: dict | None = None) -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": module_id,
        "description": "",
        "position": {"x": 0, "y": 0},
        "settings": settings or {},
        "locked": False,
    }


def _insert_dynamic_module_types(db_engine) -> None:
    rows = (
        (
            "test_dynamic_outputs", "Dynamische Ausgänge", True,
            [{"id": "success", "label": "Erfolg", "description": ""},
             {"id": "files", "label": "Dateien", "data": True}],
            [{"key": "renditions", "label": "Renditions", "type": "rows", "default": []}],
            {"setting": "renditions", "label_key": "label", "description": "Rendition"},
        ),
        ("test_output_target", "Ausgangsziel", True, [], [], None),
    )
    with db_engine.begin() as connection:
        for type_id, name, has_input, outputs, settings, outputs_from in rows:
            connection.execute(text(
                "INSERT INTO module_types "
                "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution, outputs_from) "
                "VALUES (:id, :name, 'Test', 'test', '', :has_input, CAST(:outputs AS jsonb), "
                "CAST(:settings AS jsonb), 0, 'worker', CAST(:outputs_from AS jsonb))"
            ), {
                "id": type_id, "name": name, "has_input": has_input,
                "outputs": json.dumps(outputs), "settings": json.dumps(settings),
                "outputs_from": json.dumps(outputs_from) if outputs_from is not None else None,
            })


def _save_workflow(db_engine, renditions, *, connections=None):
    _insert_dynamic_module_types(db_engine)
    with db_engine.begin() as connection:
        workflow_id = create_workflow(connection, "Dynamic outputs", "")
        save_graph(
            connection, workflow_id, 1,
            [
                _module("producer", "test_dynamic_outputs", {"renditions": renditions}),
                _module("target", "test_output_target"),
            ],
            connections or [],
        )
    return workflow_id


def _insert_asset(db_engine, workflow_id, asset_id, output_id, created_at, position):
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO assets "
            "(id, workflow_id, name, status, list_position, metadata, origin_module_id, origin_output_id, created_at) "
            "VALUES (:id, :workflow_id, :name, 'pending', :position, '{}'::jsonb, 'producer', :output_id, :created_at)"
        ), {
            "id": asset_id, "workflow_id": workflow_id, "name": asset_id,
            "position": position, "output_id": output_id, "created_at": created_at,
        })


def test_engine_graph_routes_stable_rendition_ids_after_label_change(db_engine):
    initial_renditions = [{"id": "r_x", "label": "H.264"}, {"id": "r_y", "label": "H.265"}]
    workflow_id = _save_workflow(
        db_engine, initial_renditions,
        connections=[{
            "source_module_id": "producer", "source_output_id": "r_x", "target_module_id": "target",
        }],
    )
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        assert graph.modules["producer"].outputs == ("r_x", "r_y", "success")
        assert ("producer", "r_x") in graph.routes

    before = module_outputs(
        [{"id": "success", "label": "Erfolg"}],
        {"setting": "renditions", "label_key": "label", "description": "Rendition"},
        {"renditions": initial_renditions},
    )
    changed_renditions = [{"id": "r_x", "label": "Full HD"}, {"id": "r_y", "label": "H.265"}]
    after = module_outputs(
        [{"id": "success", "label": "Erfolg"}],
        {"setting": "renditions", "label_key": "label", "description": "Rendition"},
        {"renditions": changed_renditions},
    )
    assert [output["id"] for output in before] == [output["id"] for output in after]
    assert before[0]["label"] == "H.264"
    assert after[0]["label"] == "Full HD"

    with db_engine.begin() as connection:
        save_graph(
            connection, workflow_id, 2,
            [
                _module("producer", "test_dynamic_outputs", {"renditions": changed_renditions}),
                _module("target", "test_output_target"),
            ],
            [{"source_module_id": "producer", "source_output_id": "r_x", "target_module_id": "target"}],
        )
        graph = load_graph(connection, workflow_id)
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status, current_module_id, step_status, list_position, metadata) "
            "VALUES ('route-asset', :workflow_id, 'route.mov', 'in_progress', 'producer', 'running', 1, '{}'::jsonb)"
        ), {"workflow_id": workflow_id})
        route_asset(connection, "route-asset", graph, "producer", "r_x")
        routed_module = connection.execute(text(
            "SELECT current_module_id FROM assets WHERE id = 'route-asset'"
        )).scalar_one()
    assert graph.modules["producer"].outputs == ("r_x", "r_y", "success")
    assert graph.routes[("producer", "r_x")] == "target"
    assert routed_module == "target"


def test_api_saves_present_dynamic_output_and_rejects_removed_output(
    db_engine, api_client, locked_workflow,
):
    _insert_dynamic_module_types(db_engine)
    client, workflow, headers = locked_workflow("Dynamic output validation")
    modules = [
        _module("producer", "test_dynamic_outputs", {"renditions": [{"id": "r_x", "label": "H.264"}]}),
        _module("target", "test_output_target"),
    ]
    connection = [{"source_module_id": "producer", "source_output_id": "r_x", "target_module_id": "target"}]
    accepted = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={"base_version": 1, "modules": modules, "connections": connection},
        headers=headers,
    )
    assert accepted.status_code == 200
    assert accepted.json()["version"] == 2

    modules[0]["settings"] = {"renditions": [{"id": "r_y", "label": "H.265"}]}
    rejected = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={"base_version": 2, "modules": modules, "connections": connection},
        headers=headers,
    )
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Unbekannter Ausgang r_x an Modul producer"


def test_graph_output_counters_respect_counters_since_and_use_one_grouped_read(
    db_engine, api_client, locked_workflow,
):
    _insert_dynamic_module_types(db_engine)
    client, workflow, _ = locked_workflow("Dynamic output counters")
    workflow_id = workflow["id"]
    with db_engine.begin() as connection:
        save_graph(connection, workflow_id, 1, [
            _module("producer", "test_dynamic_outputs", {"renditions": [
                {"id": "r_x", "label": "H.264"},
                {"id": "r_y", "label": "H.265"},
                {"id": "r_z", "label": "AV1"},
            ]}),
            _module("target", "test_output_target"),
        ], [])
    _insert_asset(db_engine, workflow_id, "asset-old", "r_x", NOW - timedelta(seconds=1), 1)
    _insert_asset(db_engine, workflow_id, "asset-new-x", "r_x", NOW, 2)
    _insert_asset(db_engine, workflow_id, "asset-new-y", "r_y", NOW, 3)

    statements = []
    def record_grouped_output_query(conn, cursor, statement, parameters, context, executemany):
        if "origin_output_id" in statement and "GROUP BY" in statement.upper():
            statements.append(statement)

    from sqlalchemy import event
    event.listen(db_engine, "before_cursor_execute", record_grouped_output_query)
    try:
        all_time = client.get(f"/api/v1/workflows/{workflow_id}/graph").json()
    finally:
        event.remove(db_engine, "before_cursor_execute", record_grouped_output_query)
    counters = {module["id"]: module["counters"] for module in all_time["modules"]}
    assert counters["producer"]["outputs"] == {"r_x": 2, "r_y": 1}
    assert counters["target"]["outputs"] == {}
    assert len(statements) == 1

    with db_engine.begin() as connection:
        connection.execute(text(
            "UPDATE workflows SET counters_since = :since WHERE id = :workflow_id"
        ), {"since": NOW, "workflow_id": workflow_id})
    recent = client.get(f"/api/v1/workflows/{workflow_id}/graph").json()
    counters = {module["id"]: module["counters"] for module in recent["modules"]}
    assert counters["producer"]["outputs"] == {"r_x": 1, "r_y": 1}
    assert "r_z" not in counters["producer"]["outputs"]
