"""Tests for Release A database migration."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _prepare_0005(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0005")
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-0006', 'Release A')"))
        connection.execute(text("INSERT INTO presets (id, name) VALUES ('preset-0006', 'Preset')"))
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('asset-0006', 'wf-0006', 'Asset', 'pending')"
        ))


def test_upgrade_and_downgrade_release_a_schema(db_engine):
    _prepare_0005(db_engine)

    with db_engine.begin() as connection:
        command.upgrade(_alembic_config(connection), "0006")

    inspector = inspect(db_engine)
    tables = set(inspector.get_table_names())
    assert "preset_revisions" in tables
    preset_columns = {column["name"]: column for column in inspector.get_columns("presets")}
    asset_columns = {column["name"]: column for column in inspector.get_columns("assets")}
    module_columns = {column["name"]: column for column in inspector.get_columns("module_types")}
    assert {"module_type_id", "settings", "locked_keys", "revision"} <= preset_columns.keys()
    assert {"parent_asset_id", "origin_module_id", "origin_output_id"} <= asset_columns.keys()
    assert module_columns["outputs_from"]["nullable"] is True
    assert {"ix_presets_module_type_id"} <= {
        index["name"] for index in inspector.get_indexes("presets")
    }
    assert {"ix_assets_parent_asset_id", "ix_assets_workflow_origin_module"} <= {
        index["name"] for index in inspector.get_indexes("assets")
    }
    preset_fks = {fk["name"]: fk for fk in inspector.get_foreign_keys("presets")}
    assert preset_fks["fk_presets_module_type_id_module_types"]["options"]["ondelete"] == "SET NULL"
    asset_fks = {fk["name"]: fk for fk in inspector.get_foreign_keys("assets")}
    assert asset_fks["fk_assets_parent_asset_id_assets"]["options"]["ondelete"] == "SET NULL"
    revision_fks = inspector.get_foreign_keys("preset_revisions")
    assert revision_fks[0]["options"]["ondelete"] == "CASCADE"
    preset_checks = {check["name"]: check["sqltext"] for check in inspector.get_check_constraints("presets")}
    assert "revision >= 1" in preset_checks["ck_presets_revision"]

    with db_engine.connect() as connection:
        preset = connection.execute(text(
            "SELECT module_type_id, settings, locked_keys, revision FROM presets WHERE id = 'preset-0006'"
        )).mappings().one()
        history = connection.execute(text(
            "SELECT revision, settings, locked_keys FROM preset_revisions WHERE preset_id = 'preset-0006'"
        )).mappings().one()
        asset = connection.execute(text(
            "SELECT parent_asset_id, origin_module_id, origin_output_id FROM assets WHERE id = 'asset-0006'"
        )).mappings().one()
    assert preset == {"module_type_id": None, "settings": {}, "locked_keys": [], "revision": 1}
    assert history == {"revision": 1, "settings": {}, "locked_keys": []}
    assert asset == {"parent_asset_id": None, "origin_module_id": None, "origin_output_id": None}

    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0005")

    inspector = inspect(db_engine)
    assert "preset_revisions" not in inspector.get_table_names()
    assert not {"module_type_id", "settings", "locked_keys", "revision"} & {
        column["name"] for column in inspector.get_columns("presets")
    }
    assert not {"parent_asset_id", "origin_module_id", "origin_output_id"} & {
        column["name"] for column in inspector.get_columns("assets")
    }
    assert "outputs_from" not in {column["name"] for column in inspector.get_columns("module_types")}
