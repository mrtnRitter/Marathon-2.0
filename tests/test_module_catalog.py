"""Tests for repository module catalog discovery and database synchronization."""

# IMPORTS
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from auth_helpers import sign_in
from sqlalchemy import text

from marathon.modules import (CatalogError, build_catalog, catalog_module, load_catalog, module_outputs, required_keys, profile_kinds, validate_module_profile)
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

    assert [setting["key"] for setting in catalog["copy"]["settings"]] == [
        "target", "name_pattern", "checksum", "numbered", "parallel",
    ]
    assert [setting["key"] for setting in catalog["move"]["settings"]] == [
        "target", "name_pattern", "parallel",
    ]
    assert [setting["key"] for setting in catalog["rename"]["settings"]] == [
        "prefix", "suffix", "pattern", "numbered",
    ]


def test_load_catalog_contains_watchfolder():
    spec = next(spec for spec in load_catalog() if spec["id"] == "watchfolder")

    assert spec == {key: watchfolder.MODULE[key] for key in (*required_keys, "execution")} | {
        "outputs_from": None, "profiles": [],
    }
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
        "watchfolder", "wait", "copy", "move", "rename", "priolist", "analyse"
    )} == {
        "watchfolder": "none",
        "analyse": "worker",
        "wait": "engine",
        "copy": "worker",
        "move": "worker",
        "rename": "worker",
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


def test_sync_new_worker_skills_and_standard_presets(db_engine):
    new_worker = {
        **_spec("new-worker", 1),
        "execution": "worker",
        "settings": [
            {"key": "enabled", "label": "Enabled", "default": True},
            {"key": "target", "label": "Target", "default": "/work"},
        ],
    }
    watchfolder_spec = {
        **_spec("watchfolder", 2),
        "settings": [{"key": "path", "label": "Path", "default": "/watch"}],
    }

    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO workers (id, name, status, skills) "
            "VALUES ('server-worker', 'Server-Worker', 'ready', '[\"base\"]'::jsonb)"
        ))
        assert sync_module_types(connection, [new_worker, watchfolder_spec]) == 2
        initial_skills = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()
        connection.execute(text(
            "UPDATE workers SET skills = '[\"base\", \"watchfolder\"]'::jsonb WHERE id = 'server-worker'"
        ))
        assert sync_module_types(connection, [new_worker, watchfolder_spec]) == 2
        skills_after_resync = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()
        presets = connection.execute(text(
            "SELECT id, name, description, owner_user_id, settings, locked_keys, hidden_keys, "
            "is_standard, revision FROM presets WHERE module_type_id = 'new-worker'"
        )).mappings().all()
        history = connection.execute(text(
            "SELECT revision, settings, locked_keys, hidden_keys FROM preset_revisions "
            "WHERE preset_id = :preset_id"
        ), {"preset_id": presets[0]["id"]}).mappings().one()
        share = connection.execute(text(
            "SELECT object_type, object_id, user_id, access FROM object_shares "
            "WHERE object_id = :preset_id"
        ), {"preset_id": presets[0]["id"]}).mappings().one()
        preset_counts = connection.execute(text(
            "SELECT module_type_id, count(*) AS count FROM presets WHERE is_standard "
            "GROUP BY module_type_id ORDER BY module_type_id"
        )).mappings().all()

    assert initial_skills == ["base", "new-worker", "watchfolder"]
    assert skills_after_resync == ["base", "watchfolder"]
    assert len(presets) == 1
    assert presets[0] == {
        "id": presets[0]["id"],
        "name": "new-worker",
        "description": "",
        "owner_user_id": None,
        "settings": {"enabled": True, "target": "/work"},
        "locked_keys": [],
        "hidden_keys": [],
        "is_standard": True,
        "revision": 1,
    }
    assert history == {
        "revision": 1,
        "settings": {"enabled": True, "target": "/work"},
        "locked_keys": [],
        "hidden_keys": [],
    }
    assert share == {
        "object_type": "preset",
        "object_id": presets[0]["id"],
        "user_id": None,
        "access": "use",
    }
    assert preset_counts == [
        {"module_type_id": "new-worker", "count": 1},
        {"module_type_id": "watchfolder", "count": 1},
    ]



def test_sync_preserves_custom_standard_preset_name_and_migrates_legacy_name(db_engine):
    spec = {
        **_spec("sync-standard", 1),
        "name": "Bausteinname",
        "settings": [{"key": "enabled", "label": "Enabled", "default": True}],
    }
    with db_engine.begin() as connection:
        assert sync_module_types(connection, [spec]) == 1
        connection.execute(text(
            "UPDATE presets SET name = 'Schneewittchen' WHERE module_type_id = 'sync-standard' AND is_standard"
        ))
        sync_module_types(connection, [spec])
        preserved_name = connection.execute(text(
            "SELECT name FROM presets WHERE module_type_id = 'sync-standard' AND is_standard"
        )).scalar_one()
        connection.execute(text(
            "UPDATE presets SET name = '  StAnDaRd  ' WHERE module_type_id = 'sync-standard' AND is_standard"
        ))
        sync_module_types(connection, [spec])
        migrated_name = connection.execute(text(
            "SELECT name FROM presets WHERE module_type_id = 'sync-standard' AND is_standard"
        )).scalar_one()

    assert preserved_name == "Schneewittchen"
    assert migrated_name == "Bausteinname"


def _worker_spec(type_id: str, sort_order: int, execution: str = "worker") -> dict[str, Any]:
    return {**_spec(type_id, sort_order), "execution": execution}


@pytest.mark.parametrize("seed_first", [True, False], ids=["seed-before-sync", "sync-before-seed"])
def test_fresh_start_worker_skills_follow_catalog_order(db_engine, seed_first):
    from marathon.server.config import ServerConfig
    from marathon.server.db.seed import seed_defaults

    specs = [
        _worker_spec("watchfolder", 1, "none"),
        _worker_spec("alpha-worker", 2),
        _worker_spec("zeta-worker", 2),
    ]
    with db_engine.begin() as connection:
        if seed_first:
            seed_defaults(connection, ServerConfig())
            sync_module_types(connection, specs)
        else:
            sync_module_types(connection, specs)
            seed_defaults(connection, ServerConfig())
        skills = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()

    assert skills == ["watchfolder", "alpha-worker", "zeta-worker"]


def test_worker_type_added_by_later_sync_is_appended(db_engine):
    from marathon.server.config import ServerConfig
    from marathon.server.db.seed import seed_defaults

    with db_engine.begin() as connection:
        seed_defaults(connection, ServerConfig())
        assert sync_module_types(connection, [_worker_spec("first-worker", 1)]) == 1
        assert sync_module_types(connection, [_worker_spec("later-worker", 2)]) == 1
        skills = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()

    assert skills == ["first-worker", "later-worker"]


def test_removed_known_worker_type_stays_removed_after_sync_and_seed(db_engine):
    from marathon.server.config import ServerConfig
    from marathon.server.db.seed import seed_defaults

    spec = _worker_spec("admin-removed", 1)
    with db_engine.begin() as connection:
        assert sync_module_types(connection, [spec]) == 1
        seed_defaults(connection, ServerConfig())
        connection.execute(text(
            "UPDATE workers SET skills = '[]'::jsonb WHERE id = 'server-worker'"
        ))
        assert sync_module_types(connection, [spec]) == 1
        seed_defaults(connection, ServerConfig())
        skills = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()

    assert skills == []


def test_build_catalog_preserves_profiles_and_rejects_invalid_shape():
    descriptor = _spec("profiles")
    descriptor["profiles"] = [{"kind": "x", "label": "X", "fields": []}]
    spec = build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])[0]
    assert spec["profiles"] == descriptor["profiles"]
    spec["profiles"][0]["label"] = "changed"
    assert descriptor["profiles"][0]["label"] == "X"
    descriptor["profiles"] = {"kind": "x"}
    with pytest.raises(CatalogError, match="ungültige profiles"):
        build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])


@pytest.mark.parametrize("attributes", [{"row": ""}, {"row": 1}, {"advanced": "ja"}, {"advanced": False}])
def test_build_catalog_rejects_invalid_profile_field_layout(attributes):
    field = {"key": "width", "label": "Breite", "type": "number", **attributes}
    descriptor = {**_spec("profiles"), "profiles": [{"kind": "x", "label": "X", "fields": [field]}]}

    with pytest.raises(CatalogError, match="^Modul x: ungültige profiles$"):
        build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])


def test_build_catalog_preserves_valid_profile_field_layout():
    field = {"key": "width", "label": "Breite", "type": "number", "row": "frame", "advanced": True}
    descriptor = {**_spec("profiles"), "profiles": [{"kind": "x", "label": "X", "fields": [field]}]}

    spec = build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])[0]

    assert spec["profiles"][0]["fields"] == [field]


def test_module_profile_helpers_return_hooks_or_empty_results():
    assert profile_kinds("unknown_module") == {}
    assert validate_module_profile("unknown_module", "x", {}) is None


@pytest.fixture
def path_row_descriptor(monkeypatch):
    from marathon.modules import transcode

    monkeypatch.setitem(transcode.MODULE, "settings", [
        {"key": "source", "label": "Quelle", "type": "path", "default": r"D:\Source"},
        {"key": "renditions", "label": "Ausgänge", "type": "rows", "default": [], "columns": [
            {"key": "name", "label": "Name", "type": "text"},
            {"key": "target", "label": "Ordner", "type": "path"},
            {"key": "archive", "label": "Archiv", "type": "path", "default": r"D:\Archive"},
        ]},
        {"key": "other", "label": "Weiterer Ordner", "type": "path", "default": ""},
    ])


def test_module_path_refs_includes_row_paths_in_order(path_row_descriptor):
    from marathon.common.path_ref import PathRef
    from marathon.modules import module_path_refs

    settings = {"renditions": [
        {"name": "first", "target": r"\\srv\share\out", "archive": ""},
        {"name": "second"},
    ]}
    assert module_path_refs("transcode", settings) == [
        ("source", PathRef("local", None, r"D:\Source")),
        ("renditions[0].target", PathRef("network", None, r"\\srv\share\out")),
        ("renditions[0].archive", PathRef("local", None, "")),
        ("renditions[1].target", PathRef("local", None, "")),
        ("renditions[1].archive", PathRef("local", None, r"D:\Archive")),
        ("other", PathRef("local", None, "")),
    ]


def test_set_setting_path_copies_settings_and_changes_only_selected_cell():
    from marathon.modules import set_setting_path

    settings = {"source": "source", "renditions": [
        {"target": "first"}, {"target": "second", "name": "keep"},
    ]}
    original = deepcopy(settings)
    updated = set_setting_path(settings, "renditions[1].target", "new")
    assert updated == {"source": "source", "renditions": [
        {"target": "first"}, {"target": "new", "name": "keep"},
    ]}
    assert set_setting_path(updated, "source", "new source") == {**updated, "source": "new source"}
    assert settings == original


def test_setting_path_label_uses_descriptor_labels(path_row_descriptor):
    from marathon.modules import setting_path_label

    assert setting_path_label("transcode", "source") == "Quelle"
    assert setting_path_label("transcode", "renditions[1].target") == "Ausgänge 2: Ordner"


_SELECT_RULE = {"if": {"container": ["MP4"]}, "options": ["H.264"]}


@pytest.mark.parametrize("attributes", [
    {"aliases": {"AVC": "H.264"}},
    {"type": "text", "aliases": {"AVC": "H.264"}},
    {"options_if": _SELECT_RULE},
    {"options_if": [None]},
    {"options_if": [{"if": {}}]},
    {"options_if": [{**_SELECT_RULE, "if": {}}]},
    {"options_if": [{**_SELECT_RULE, "if": []}]},
    {"options_if": [{**_SELECT_RULE, "if": {1: ["MP4"]}}]},
    {"options_if": [{**_SELECT_RULE, "if": {"container": "MP4"}}]},
    {"options_if": [{**_SELECT_RULE, "options": []}]},
    {"options_if": [{**_SELECT_RULE, "options": "H.264"}]},
    {"options_if": [{**_SELECT_RULE, "options": ["H.265"]}]},
    {"options_if": [{**_SELECT_RULE, "extra": True}]},
    {"type": "text", "options_if": [_SELECT_RULE]},
])
def test_build_catalog_rejects_invalid_profile_selection_metadata(attributes):
    field = {"key": "codec", "label": "Codec", "type": "select", "options": ["H.264"], **attributes}
    descriptor = {**_spec("profiles"), "profiles": [{"kind": "x", "label": "X", "fields": [field]}]}
    with pytest.raises(CatalogError, match="^Modul x: ungültige profiles$"):
        build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])


def test_build_catalog_preserves_valid_profile_selection_metadata():
    field = {"key": "codec", "label": "Codec", "type": "select", "options": ["H.264", "H.265"],
             "options_if": [_SELECT_RULE]}
    descriptor = {**_spec("profiles"), "profiles": [{"kind": "x", "label": "X", "fields": [field]}]}
    assert build_catalog([SimpleNamespace(__name__="x", MODULE=descriptor)])[0]["profiles"][0]["fields"] == [field]
