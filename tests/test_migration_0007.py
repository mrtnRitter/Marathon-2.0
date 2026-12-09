"""Tests for Release B database migration."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
import json
import pytest

from marathon.server.db.catalog_writes import sync_module_types
from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def test_upgrade_release_b_schema_and_data(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0006")
        connection.execute(text(
            "INSERT INTO module_types "
            "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution) "
            "VALUES ('old-type', 'Old', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 0, 'none')"
        ))
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id) "
            "VALUES ('old-preset', 'Old preset', 'old-type'), ('unbound-preset', 'Unbound', NULL)"
        ))
        connection.execute(text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
            "VALUES ('old-preset', 1, '{}'::jsonb, '[]'::jsonb), "
            "('unbound-preset', 1, '{}'::jsonb, '[]'::jsonb)"
        ))
        connection.execute(text(
            "INSERT INTO workers (id, name, status, skills) "
            "VALUES ('server-worker', 'Server-Worker', 'ready', '[\"copy_file\"]'::jsonb)"
        ))
        command.upgrade(_alembic_config(connection), "head")

        share = connection.execute(text(
            "SELECT object_type, object_id, user_id, access FROM object_shares "
            "WHERE object_id = 'old-preset'"
        )).mappings().one()
        share_count = connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE object_type = 'preset'"
        )).scalar_one()
        skills = connection.execute(text(
            "SELECT skills FROM workers WHERE id = 'server-worker'"
        )).scalar_one()
        defaults = connection.execute(text(
            "SELECT hidden_keys, is_standard, deleted_at FROM presets WHERE id = 'old-preset'"
        )).mappings().one()
        revision_defaults = connection.execute(text(
            "SELECT hidden_keys FROM preset_revisions WHERE preset_id = 'old-preset' AND revision = 1"
        )).scalar_one()
        progress_triggers = connection.execute(text(
            "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'job_progress'::regclass AND NOT tgisinternal"
        )).scalar_one()

        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', 'old-preset', NULL, 'use') ON CONFLICT DO NOTHING"
        ))
        assert connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE object_type = 'preset' AND object_id = 'old-preset'"
        )).scalar_one() == 1
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, is_standard) "
            "VALUES ('standard-one', 'Standard', 'old-type', true)"
        ))
        with pytest.raises(IntegrityError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO presets (id, name, module_type_id, is_standard) "
                    "VALUES ('standard-two', 'Standard', 'old-type', true)"
                ))

    inspector = inspect(db_engine)
    assert "job_progress" in inspector.get_table_names()
    preset_columns = {column["name"]: column for column in inspector.get_columns("presets")}
    revision_columns = {column["name"]: column for column in inspector.get_columns("preset_revisions")}
    job_asset_columns = {column["name"]: column for column in inspector.get_columns("job_assets")}
    assert {"hidden_keys", "is_standard", "deleted_at"} <= preset_columns.keys()
    assert preset_columns["hidden_keys"]["nullable"] is False
    assert preset_columns["is_standard"]["nullable"] is False
    assert preset_columns["deleted_at"]["nullable"] is True
    assert "hidden_keys" in revision_columns and revision_columns["hidden_keys"]["nullable"] is False
    assert {"report", "rate", "rate_unit"} <= job_asset_columns.keys()
    assert all(job_asset_columns[name]["nullable"] for name in ("report", "rate", "rate_unit"))
    assert {index["name"] for index in inspector.get_indexes("presets")} >= {
        "uq_presets_module_type_standard"
    }
    progress_columns = {column["name"]: column for column in inspector.get_columns("job_progress")}
    assert {"done", "rate", "rate_unit", "eta_s", "updated_at"} <= progress_columns.keys()
    assert progress_columns["done"]["nullable"] is True
    progress_fk = inspector.get_foreign_keys("job_progress")
    assert progress_fk[0]["referred_table"] == "jobs"
    assert progress_fk[0]["options"]["ondelete"] == "CASCADE"
    checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints("job_progress")}
    assert "done >= 0" in checks["ck_job_progress_done"]
    assert "done <= 1" in checks["ck_job_progress_done"]
    object_share_checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints("object_shares")}
    assert "preset" in object_share_checks["ck_object_shares_object_type"]
    edit_lock_checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints("edit_locks")}
    assert "workflow" in edit_lock_checks["ck_edit_locks_object_type"]
    assert share == {"object_type": "preset", "object_id": "old-preset", "user_id": None, "access": "use"}
    assert share_count == 1
    assert skills == ["copy_file", "delete_file", "transcode"]
    assert defaults == {"hidden_keys": [], "is_standard": False, "deleted_at": None}
    assert revision_defaults == []
    assert progress_triggers == 0



def _snapshot_0006_rows(connection):
    presets = connection.execute(text(
        "SELECT id, name, description, owner_user_id, module_type_id, settings, locked_keys, revision "
        "FROM presets ORDER BY id"
    )).mappings().all()
    revisions = connection.execute(text(
        "SELECT preset_id, revision, settings, locked_keys FROM preset_revisions "
        "ORDER BY preset_id, revision"
    )).mappings().all()
    shares = connection.execute(text(
        "SELECT object_type, object_id, user_id, access FROM object_shares "
        "ORDER BY object_type, object_id, user_id NULLS FIRST"
    )).mappings().all()
    return [list(map(dict, rows)) for rows in (presets, revisions, shares)]


def test_upgrade_downgrade_preserves_0006_preset_and_share_rows(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0006")
        connection.execute(text(
            "INSERT INTO module_types "
            "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution) "
            "VALUES ('roundtrip-type', 'Roundtrip', 'test', 'test', '', false, '[]'::jsonb, '[]'::jsonb, 0, 'none')"
        ))
        connection.execute(text(
            "INSERT INTO users (id, email, display_name, role) "
            "VALUES ('roundtrip-user', 'roundtrip@example.test', 'Roundtrip', 'user')"
        ))
        connection.execute(text(
            "INSERT INTO presets "
            "(id, name, description, owner_user_id, module_type_id, settings, locked_keys, revision) "
            "VALUES ('roundtrip-preset', 'Custom', 'Keep me', 'roundtrip-user', 'roundtrip-type', "
            "'{\"value\": 3}'::jsonb, '[\"value\"]'::jsonb, 1), "
            "('migration-share-preset', 'Shared by migration', '', NULL, 'roundtrip-type', '{}'::jsonb, '[]'::jsonb, 1)"
        ))
        connection.execute(text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
            "VALUES ('roundtrip-preset', 1, '{\"value\": 3}'::jsonb, '[\"value\"]'::jsonb), "
            "('migration-share-preset', 1, '{}'::jsonb, '[]'::jsonb)"
        ))
        connection.execute(text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('workflow', 'roundtrip-workflow', 'roundtrip-user', 'edit')"
        ))
        before = _snapshot_0006_rows(connection)

        command.upgrade(_alembic_config(connection), "head")
        migration_share = connection.execute(text(
            "SELECT object_type, object_id, user_id, access FROM object_shares "
            "WHERE object_id = 'migration-share-preset'"
        )).mappings().one()
        assert migration_share == {
            "object_type": "preset", "object_id": "migration-share-preset",
            "user_id": None, "access": "use",
        }
        command.downgrade(_alembic_config(connection), "0006")
        after = _snapshot_0006_rows(connection)

    assert after == before
    assert "job_progress" not in inspect(db_engine).get_table_names()


def test_standard_preset_name_is_reversible_with_catalog_sync(db_engine):
    legacy_settings = {"count": 3}
    spec = {
        "id": "standard-type", "name": "Standard type", "category": "test", "icon": "test",
        "description": "", "has_input": False, "outputs": [],
        "settings": [{"key": "count", "default": 5}], "sort_order": 0, "execution": "worker",
    }
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0006")
        connection.execute(text(
            "INSERT INTO module_types "
            "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution) "
            "VALUES ('standard-type', 'Standard type', 'test', 'test', '', false, '[]'::jsonb, "
            "CAST(:settings AS jsonb), 0, 'worker')"
        ), {"settings": json.dumps(spec["settings"])})
        connection.execute(text(
            "INSERT INTO presets "
            "(id, name, description, module_type_id, settings, locked_keys, revision) "
            "VALUES ('legacy-standard', 'sTaNdArD', 'Legacy description', 'standard-type', "
            "CAST(:settings AS jsonb), '[\"count\"]'::jsonb, 1)"
        ), {"settings": json.dumps(legacy_settings)})
        connection.execute(text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
            "VALUES ('legacy-standard', 1, CAST(:settings AS jsonb), '[\"count\"]'::jsonb)"
        ), {"settings": json.dumps(legacy_settings)})

        command.upgrade(_alembic_config(connection), "head")
        assert sync_module_types(connection, [spec]) == 1
        presets = connection.execute(text(
            "SELECT id, name, settings, locked_keys, hidden_keys, is_standard, revision "
            "FROM presets WHERE module_type_id = 'standard-type' ORDER BY is_standard, id"
        )).mappings().all()
        shares = connection.execute(text(
            "SELECT object_id, access FROM object_shares WHERE object_type = 'preset' "
            "AND object_id IN ('legacy-standard', (SELECT id FROM presets WHERE is_standard)) "
            "ORDER BY object_id"
        )).mappings().all()
        legacy_revision = connection.execute(text(
            "SELECT revision, settings, locked_keys, hidden_keys FROM preset_revisions "
            "WHERE preset_id = 'legacy-standard'"
        )).mappings().one()

        command.downgrade(_alembic_config(connection), "0006")
        restored = connection.execute(text(
            "SELECT id, name, settings, locked_keys, revision FROM presets WHERE id = 'legacy-standard'"
        )).mappings().one()
        restored_revision = connection.execute(text(
            "SELECT revision, settings, locked_keys FROM preset_revisions WHERE preset_id = 'legacy-standard'"
        )).mappings().one()
        remaining_presets = connection.execute(text(
            "SELECT count(*) FROM presets WHERE module_type_id = 'standard-type'"
        )).scalar_one()
        remaining_preset_shares = connection.execute(text(
            "SELECT count(*) FROM object_shares WHERE object_type = 'preset'"
        )).scalar_one()

    assert len(presets) == 2
    legacy = next(preset for preset in presets if preset["id"] == "legacy-standard")
    standard = next(preset for preset in presets if preset["is_standard"])
    assert legacy == {
        "id": "legacy-standard", "name": "Standard (bisher)", "settings": legacy_settings,
        "locked_keys": ["count"], "hidden_keys": [], "is_standard": False, "revision": 1,
    }
    assert standard["name"] == "Standard"
    assert standard["settings"] == {"count": 5}
    assert standard["locked_keys"] == standard["hidden_keys"] == []
    assert standard["revision"] == 1
    assert len(shares) == 2 and all(share["access"] == "use" for share in shares)
    assert legacy_revision == {
        "revision": 1, "settings": legacy_settings, "locked_keys": ["count"], "hidden_keys": [],
    }
    assert restored == {
        "id": "legacy-standard", "name": "Standard", "settings": legacy_settings,
        "locked_keys": ["count"], "revision": 1,
    }
    assert restored_revision == {"revision": 1, "settings": legacy_settings, "locked_keys": ["count"]}
    assert remaining_presets == 1
    assert remaining_preset_shares == 0


def test_downgrade_restores_only_presets_renamed_by_migration(db_engine):
    spec = {
        "id": "tracked-standard-type", "name": "Tracked standard type", "category": "test",
        "icon": "test", "description": "", "has_input": False, "outputs": [],
        "settings": [{"key": "count", "default": 5}], "sort_order": 0, "execution": "worker",
    }
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0006")
        connection.execute(text(
            "INSERT INTO module_types "
            "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution) "
            "VALUES ('tracked-standard-type', 'Tracked standard type', 'test', 'test', '', false, "
            "'[]'::jsonb, CAST(:settings AS jsonb), 0, 'worker')"
        ), {"settings": json.dumps(spec["settings"])})
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, settings, locked_keys, revision) "
            "VALUES ('preset-a', 'Standard (bisher)', 'tracked-standard-type', '{}'::jsonb, '[]'::jsonb, 1), "
            "('preset-b', 'Standard', 'tracked-standard-type', '{}'::jsonb, '[]'::jsonb, 1)"
        ))
        connection.execute(text(
            "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
            "VALUES ('preset-a', 1, '{}'::jsonb, '[]'::jsonb), ('preset-b', 1, '{}'::jsonb, '[]'::jsonb)"
        ))

        command.upgrade(_alembic_config(connection), "head")
        assert sync_module_types(connection, [spec]) == 1
        command.downgrade(_alembic_config(connection), "0006")
        restored_names = dict(connection.execute(text(
            "SELECT id, name FROM presets WHERE id IN ('preset-a', 'preset-b') ORDER BY id"
        )).all())
        tables = set(inspect(connection).get_table_names())

    assert restored_names == {"preset-a": "Standard (bisher)", "preset-b": "Standard"}
    assert "migration_0007_renamed_presets" not in tables
