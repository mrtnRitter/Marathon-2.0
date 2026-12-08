"""Tests for repository module catalog discovery and database synchronization."""

# IMPORTS
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from auth_helpers import sign_in
from sqlalchemy import text

from marathon.modules import CatalogError, build_catalog, catalog_module, load_catalog, module_outputs, required_keys
from marathon.modules import priolist, watchfolder
from marathon.server.app import create_app
from marathon.server.db.catalog_writes import sync_module_types


# FUNC
def _spec(type_id: str, sort_order: int = 0) -> dict[str, Any]:
    return {
        "id": type_id,
        "name": type_id,
        "category": "test",
        "icon": "test",
        "description": "",
        "has_input": False,
        "outputs": [],
        "settings": [],
        "sort_order": sort_order,
    }


def test_catalog_file_operations_include_pattern_settings():
    catalog = {spec["id"]: spec for spec in load_catalog()}

    assert [setting["key"] for setting in catalog["copy_file"]["settings"]] == [
        "target", "name_pattern", "checksum", "numbered", "parallel",
    ]
    assert [setting["key"] for setting in catalog["move_file"]["settings"]] == [
        "target", "name_pattern", "parallel",
    ]
    assert [setting["key"] for setting in catalog["rename_file"]["settings"]] == [
        "prefix", "suffix", "pattern", "numbered",
    ]


def test_load_catalog_contains_watchfolder():
    spec = next(spec for spec in load_catalog() if spec["id"] == "watchfolder")

    assert spec == {key: watchfolder.MODULE[key] for key in (*required_keys, "execution")} | {"outputs_from": None}
    assert [setting["key"] for setting in spec["settings"]] == [
        "path", "include", "exclude", "wait_s", "recursive",
    ]
    assert spec["has_input"] is False
    assert [output["id"] for output in spec["outputs"]] == ["success"]


def test_execution_defaults_to_none():
    module = SimpleNamespace(__name__="x", MODULE=_spec("a"))

    assert build_catalog([module])[0]["execution"] == "none"


def test_invalid_execution_raises():
    module = SimpleNamespace(__name__="x", MODULE={**_spec("a"), "execution": "gpu"})

    with pytest.raises(CatalogError, match="Modul x: ungültige execution: gpu"):
        build_catalog([module])


def test_catalog_execution_values():
    catalog = {spec["id"]: spec["execution"] for spec in load_catalog()}

    assert {module_id: catalog[module_id] for module_id in (
        "watchfolder", "wait", "copy_file", "move_file", "rename_file", "priolist"
    )} == {
        "watchfolder": "none",
        "wait": "engine",
        "copy_file": "worker",
        "move_file": "worker",
        "rename_file": "worker",
        "priolist": "none",
    }
    from marathon.modules import execution_values

    assert execution_values == ("worker", "engine", "none")


def test_priolist_list_output_is_data():
    output = next(output for output in priolist.MODULE["outputs"] if output["id"] == "list")

    assert output["data"] is True


def test_build_catalog_rejects_missing_key():
    module = SimpleNamespace(__name__="x", MODULE={"id": "a"})

    with pytest.raises(CatalogError, match="Modul x: Schlüssel fehlt: name"):
        build_catalog([module])


def test_build_catalog_rejects_duplicate_id():
    modules = [SimpleNamespace(__name__=name, MODULE=_spec("a")) for name in ("one", "two")]

    with pytest.raises(CatalogError, match="Modultyp-ID doppelt: a"):
        build_catalog(modules)


def test_build_catalog_sorts_and_skips_modules_without_descriptor():
    modules = [
        SimpleNamespace(__name__="b", MODULE=_spec("b", 2)),
        SimpleNamespace(__name__="z", MODULE=_spec("z", 1)),
        SimpleNamespace(__name__="a", MODULE=_spec("a", 1)),
        SimpleNamespace(__name__="empty"),
    ]

    catalog = build_catalog(modules)

    assert [spec["id"] for spec in catalog] == ["a", "z", "b"]
    catalog[0]["name"] = "changed"
    assert modules[2].MODULE["name"] == "a"


def test_catalog_module_lookup():
    assert catalog_module("watchfolder") is watchfolder
    assert catalog_module("nope") is None


def test_sync_module_types_upserts(db_engine):
    spec = next(spec for spec in load_catalog() if spec["id"] == "watchfolder")
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO module_types "
                "(id, name, category, icon, description, has_input, outputs, settings, sort_order) "
                "VALUES ('source', 'Quelle', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 0)"
            )
        )
        assert sync_module_types(connection, [spec]) == 1
        changed_spec = {**deepcopy(spec), "name": "Geändert"}
        assert sync_module_types(connection, [changed_spec]) == 1
        row = connection.execute(
            text("SELECT name, settings, outputs_from, outputs_from IS NULL AS outputs_from_is_null "
            "FROM module_types WHERE id = 'watchfolder'")
        ).mappings().one()
        source_name = connection.execute(
            text("SELECT name FROM module_types WHERE id = 'source'")
        ).scalar_one()
        count = connection.execute(text("SELECT COUNT(*) FROM module_types")).scalar_one()

    assert row["name"] == "Geändert"
    assert row["settings"] == spec["settings"]
    assert row["outputs_from"] is None
    assert row["outputs_from_is_null"] is True
    assert source_name == "Quelle"
    assert count == 2


def test_sync_writes_execution(db_engine):
    wait_spec = next(spec for spec in load_catalog() if spec["id"] == "wait")

    with db_engine.begin() as connection:
        assert sync_module_types(connection, [wait_spec]) == 1
        execution = connection.execute(
            text("SELECT execution FROM module_types WHERE id = 'wait'")
        ).scalar_one()

    assert execution == "engine"


def test_sync_writes_outputs_from_as_jsonb(db_engine):
    descriptor = _spec("rows")
    descriptor["settings"] = [{"key": "renditions", "type": "rows"}]
    descriptor["outputs_from"] = {
        "setting": "renditions", "label_key": "name", "description": "Rendition",
    }
    spec = build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])[0]

    with db_engine.begin() as connection:
        assert sync_module_types(connection, [spec]) == 1
        stored = connection.execute(
            text("SELECT outputs_from FROM module_types WHERE id = 'rows'")
        ).scalar_one()

    assert stored == descriptor["outputs_from"]


def test_app_syncs_catalog_only_when_enabled(db_engine, tmp_path):
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")

    _test_app = create_app(static_dir=tmp_path, engine=db_engine)

    sign_in(_test_app)

    with TestClient(_test_app) as client:
        existing = client.get("/api/v1/module-types")
    assert existing.status_code == 200
    assert all(spec["id"] != "watchfolder" for spec in existing.json())

    _test_app = create_app(static_dir=tmp_path, engine=db_engine, sync_catalog=True)

    sign_in(_test_app)

    with TestClient(_test_app) as client:
        synced = client.get("/api/v1/module-types")
    assert synced.status_code == 200
    watchfolder_spec = next(spec for spec in synced.json() if spec["id"] == "watchfolder")
    assert len(watchfolder_spec["settings"]) == 5
    assert watchfolder_spec["outputs_from"] is None


# Release A: outputs derived from row settings.
def test_build_catalog_validates_and_copies_outputs_from():
    descriptor = _spec("rows")
    descriptor["settings"] = [{"key": "renditions", "type": "rows"}]
    descriptor["outputs_from"] = {
        "setting": "renditions", "label_key": "name", "description": "Rendered file",
    }
    module = SimpleNamespace(__name__="x", MODULE=descriptor)

    result = build_catalog([module])[0]

    assert result["outputs_from"] == descriptor["outputs_from"]
    assert result["outputs_from"] is not descriptor["outputs_from"]
    result["outputs_from"]["setting"] = "changed"
    assert descriptor["outputs_from"]["setting"] == "renditions"


@pytest.mark.parametrize("outputs_from", [
    [],
    {"setting": "renditions", "label_key": "name"},
    {"setting": "renditions", "label_key": "name", "description": "x", "extra": "x"},
    {"setting": "renditions", "label_key": 1, "description": "x"},
])
def test_build_catalog_rejects_invalid_outputs_from_shape(outputs_from):
    descriptor = _spec("rows")
    descriptor["settings"] = [{"key": "renditions", "type": "rows"}]
    descriptor["outputs_from"] = outputs_from
    module = SimpleNamespace(__name__="x", MODULE=descriptor)

    with pytest.raises(CatalogError, match="Modul x: ungültiges outputs_from"):
        build_catalog([module])


def test_build_catalog_rejects_outputs_from_for_non_rows_setting():
    descriptor = _spec("rows")
    descriptor["settings"] = [{"key": "renditions", "type": "text"}]
    descriptor["outputs_from"] = {
        "setting": "renditions", "label_key": "name", "description": "x",
    }
    module = SimpleNamespace(__name__="x", MODULE=descriptor)

    with pytest.raises(CatalogError, match="Modul x: ungültiges outputs_from"):
        build_catalog([module])


def test_module_outputs_expands_rows_before_fixed_outputs_and_returns_copies():
    fixed = [
        {"id": "success", "label": "Success", "description": "Done"},
        {"id": "fixed", "label": "Fixed", "description": "Fixed output"},
    ]
    dynamic = {
        "setting": "renditions", "label_key": "name", "description": "Rendition",
    }
    settings = {"renditions": [
        {"id": "r-1", "name": "Small"},
        {"name": "No id"},
        {"id": 7, "name": "Invalid id"},
        {"id": "r-2", "name": ""},
        {"id": "r-1", "name": "Duplicate"},
    ]}

    result = module_outputs(fixed, dynamic, settings)

    assert result == [
        {"id": "r-1", "label": "Small", "description": "Rendition"},
        {"id": "r-2", "label": "r-2", "description": "Rendition"},
        {"id": "success", "label": "Success", "description": "Done"},
        {"id": "fixed", "label": "Fixed", "description": "Fixed output"},
    ]
    result[0]["label"] = "Changed"
    result[-1]["label"] = "Changed"
    assert fixed[0]["label"] == "Success"
    assert settings["renditions"][0]["name"] == "Small"


def test_module_outputs_uses_only_fixed_outputs_without_list_setting():
    fixed = [{"id": "success", "label": "Success"}]
    outputs_from = {"setting": "renditions", "label_key": "name", "description": "Rendition"}

    assert module_outputs(fixed, outputs_from, {}) == fixed
    assert module_outputs(fixed, outputs_from, {"renditions": {"id": "r-1"}}) == fixed
    assert module_outputs(fixed, None, {"renditions": [{"id": "r-1"}]}) == fixed


def test_module_outputs_omits_rows_that_collide_with_fixed_output_ids():
    fixed = [{"id": "r-1", "label": "Fixed", "description": "Keep fixed output"}]
    dynamic = {"setting": "renditions", "label_key": "name", "description": "Rendition"}
    settings = {"renditions": [
        {"id": "r-1", "name": "Conflicting row"},
        {"id": "r-2", "name": "Dynamic output"},
    ]}

    assert module_outputs(fixed, dynamic, settings) == [
        {"id": "r-2", "label": "Dynamic output", "description": "Rendition"},
        {"id": "r-1", "label": "Fixed", "description": "Keep fixed output"},
    ]
