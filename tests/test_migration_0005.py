"""Tests for local path and worker scan request migration."""

import json

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from marathon.server.db.engine import migrations_dir


def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _prepare_0004(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0004")
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-local-paths', 'Local paths')"))
        connection.execute(text("INSERT INTO workflow_versions (workflow_id, version) VALUES ('wf-local-paths', 1), ('wf-local-paths', 2)"))
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, has_input) VALUES "
            "('watchfolder', 'Watchfolder', 'test', 'box', false), "
            "('copy_file', 'Copy file', 'test', 'box', false), "
            "('move_file', 'Move file', 'test', 'box', false)"
        ))
        modules = [
            (1, "watch-network", "watchfolder", {"path": r"\\server\watch"}),
            (1, "copy-local", "copy_file", {"target": " \t/tmp/copy \t"}),
            (1, "move-network", "move_file", {"target": r"  \\server\move  "}),
            (1, "watch-object", "watchfolder", {"path": {"existing": "object"}}),
            (1, "watch-number", "watchfolder", {"path": 12}),
            (2, "watch-version-2", "watchfolder", {"path": "  ./old  "}),
        ]
        for version, module_id, type_id, settings in modules:
            connection.execute(
                text(
                    "INSERT INTO workflow_modules "
                    "(workflow_id, version, id, type_id, name, position_x, position_y, settings) "
                    "VALUES ('wf-local-paths', :version, :module_id, :type_id, :module_id, 0, 0, CAST(:settings AS jsonb))"
                ),
                {
                    "version": version,
                    "module_id": module_id,
                    "type_id": type_id,
                    "settings": json.dumps(settings),
                },
            )
        connection.execute(text(
            "INSERT INTO workers (id, name, status, skills) VALUES "
            "('worker-skill', 'Worker', 'ready', '[\"copy_file\"]'::jsonb), "
            "('worker-existing-watchfolder', 'Worker with skill', 'ready', '[\"copy_file\", \"watchfolder\"]'::jsonb)"
        ))


def _upgrade_0005(db_engine):
    with db_engine.begin() as connection:
        command.upgrade(_alembic_config(connection), "0005")


def test_upgrade_converts_only_string_paths_across_versions(db_engine):
    _prepare_0004(db_engine)
    _upgrade_0005(db_engine)

    with db_engine.connect() as connection:
        settings = dict(connection.execute(text(
            "SELECT id, settings FROM workflow_modules WHERE workflow_id = 'wf-local-paths'"
        )).all())

    assert settings["watch-network"] == {
        "path": {"location": "network", "worker_id": None, "path": r"\\server\watch"}
    }
    assert settings["copy-local"] == {
        "target": {"location": "local", "worker_id": None, "path": "/tmp/copy"}
    }
    assert settings["move-network"] == {
        "target": {"location": "network", "worker_id": None, "path": r"\\server\move"}
    }
    assert settings["watch-version-2"] == {
        "path": {"location": "local", "worker_id": None, "path": "./old"}
    }
    assert settings["watch-object"] == {"path": {"existing": "object"}}
    assert settings["watch-number"] == {"path": 12}


def test_upgrade_adds_worker_scan_schema_and_skill_once(db_engine):
    _prepare_0004(db_engine)
    _upgrade_0005(db_engine)

    inspector = inspect(db_engine)
    asset_columns = {column["name"]: column for column in inspector.get_columns("assets")}
    watch_columns = {column["name"]: column for column in inspector.get_columns("watch_modules")}
    assert asset_columns["locality_worker_id"]["type"].__class__.__name__ == "TEXT"
    assert asset_columns["locality_worker_id"]["nullable"] is True
    assert "locality_worker_id" not in {
        column for foreign_key in inspector.get_foreign_keys("assets") for column in foreign_key["constrained_columns"]
    }
    assert watch_columns["last_new_count"]["nullable"] is False
    assert str(watch_columns["last_new_count"]["default"]) == "0"

    request_columns = {column["name"] for column in inspector.get_columns("worker_scan_requests")}
    assert request_columns == {
        "id", "worker_id", "workflow_id", "module_id", "module_name", "next_scan_at", "settings",
        "created_at", "expires_at", "picked_at", "result", "error",
    }
    request_indexes = {index["name"]: index["column_names"] for index in inspector.get_indexes("worker_scan_requests")}
    assert request_indexes["ix_worker_scan_requests_worker_id_created_at"] == ["worker_id", "created_at"]
    assert request_indexes["ix_worker_scan_requests_workflow_module"] == ["workflow_id", "module_id"]
    request_fks = {tuple(fk["constrained_columns"]): fk for fk in inspector.get_foreign_keys("worker_scan_requests")}
    assert request_fks[("worker_id",)]["options"]["ondelete"] == "CASCADE"
    assert request_fks[("workflow_id",)]["options"]["ondelete"] == "CASCADE"

    with db_engine.connect() as connection:
        skills = dict(connection.execute(text(
            "SELECT id, skills FROM workers WHERE id IN ('worker-skill', 'worker-existing-watchfolder')"
        )).all())
    assert skills["worker-skill"] == ["copy_file", "watchfolder"]
    assert skills["worker-existing-watchfolder"] == ["copy_file", "watchfolder"]


def test_downgrade_restores_paths_and_removes_schema_and_skill(db_engine):
    _prepare_0004(db_engine)
    _upgrade_0005(db_engine)

    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0004")

    inspector = inspect(db_engine)
    assert "worker_scan_requests" not in inspector.get_table_names()
    assert "locality_worker_id" not in {column["name"] for column in inspector.get_columns("assets")}
    assert "last_new_count" not in {column["name"] for column in inspector.get_columns("watch_modules")}
    with db_engine.connect() as connection:
        settings = dict(connection.execute(text(
            "SELECT id, settings FROM workflow_modules WHERE workflow_id = 'wf-local-paths'"
        )).all())
        skills = dict(connection.execute(text(
            "SELECT id, skills FROM workers WHERE id IN ('worker-skill', 'worker-existing-watchfolder')"
        )).all())

    assert settings["watch-network"] == {"path": r"\\server\watch"}
    assert settings["copy-local"] == {"target": "/tmp/copy"}
    assert settings["move-network"] == {"target": r"\\server\move"}
    assert settings["watch-version-2"] == {"path": "./old"}
    assert settings["watch-object"] == {"path": {"existing": "object"}}
    assert skills == {"worker-skill": ["copy_file"], "worker-existing-watchfolder": ["copy_file"]}
