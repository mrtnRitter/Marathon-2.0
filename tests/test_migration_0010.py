"""Tests for stored module type identifier migration."""

# IMPORTS
import json

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from marathon.server.db.engine import migrations_dir


# CONFIG
_MODULE_TYPES = (
    ("qc", "analyse", "QC", "Analyse"),
    ("copy_file", "copy", "Datei kopieren", "Kopieren"),
    ("move_file", "move", "Datei verschieben", "Verschieben"),
    ("delete_file", "delete", "Löschen", "Löschen"),
    ("rename_file", "rename", "Umbenennen", "Umbenennen"),
)


# FUNC
def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _insert_module_type(connection, module_id, name, category):
    connection.execute(text(
        "INSERT INTO module_types "
        "(id, name, category, icon, description, has_input, outputs, settings, sort_order, "
        "execution, outputs_from) "
        "VALUES (:id, :name, :category, 'test', '', false, '[]'::jsonb, '[]'::jsonb, "
        "10, 'worker', NULL)"
    ), {"id": module_id, "name": name, "category": category})


def _replace_ids(values, replacements):
    return list(dict.fromkeys(replacements.get(value, value) for value in values))


def test_module_type_names_upgrade_downgrade_round_trip(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0009")
        source_rows = {}
        for old_id, new_id, old_name, _ in _MODULE_TYPES:
            _insert_module_type(connection, old_id, old_name, f"source-{old_id}")
            source_rows[old_id] = dict(connection.execute(text(
                "SELECT * FROM module_types WHERE id = :id"
            ), {"id": old_id}).mappings().one())

        _insert_module_type(connection, "copy", "Existing copy name", "existing-copy")
        existing_copy = dict(connection.execute(text(
            "SELECT * FROM module_types WHERE id = 'copy'"
        )).mappings().one())

        connection.execute(text(
            "INSERT INTO workflows (id, name) VALUES ('migration-0010', 'Migration test')"
        ))
        connection.execute(text(
            "INSERT INTO workflow_versions (workflow_id, version) VALUES ('migration-0010', 1)"
        ))
        for old_id, _, old_name, _ in _MODULE_TYPES:
            connection.execute(text(
                "INSERT INTO workflow_modules "
                "(workflow_id, version, id, type_id, name, position_x, position_y) "
                "VALUES ('migration-0010', 1, :standard_id, :type_id, :standard_name, 0, 0), "
                "('migration-0010', 1, :custom_id, :type_id, 'My custom label', 1, 0)"
            ), {
                "standard_id": f"standard-{old_id}", "custom_id": f"custom-{old_id}",
                "type_id": old_id, "standard_name": old_name,
            })
            connection.execute(text(
                "INSERT INTO presets (id, name, module_type_id) "
                "VALUES (:id, 'Preset', :type_id)"
            ), {"id": f"preset-{old_id}", "type_id": old_id})
            connection.execute(text(
                "INSERT INTO jobs (id, workflow_id, module_id, status, type_id) "
                "VALUES (:id, 'migration-0010', :module_id, 'open', :type_id)"
            ), {"id": f"job-{old_id}", "module_id": f"standard-{old_id}", "type_id": old_id})

        capabilities = ["transcode", "qc", "copy_file", "qc", "move_file", "delete_file", "rename_file"]
        skills = ["rename_file", "copy_file", "transcode", "delete_file", "move_file", "copy_file"]
        connection.execute(text(
            "INSERT INTO workers (id, name, status, capabilities, skills) "
            "VALUES ('migration-0010-worker', 'Worker', 'ready', CAST(:capabilities AS jsonb), "
            "CAST(:skills AS jsonb))"
        ), {"capabilities": json.dumps(capabilities), "skills": json.dumps(skills)})

        command.upgrade(_alembic_config(connection), "0010")
        command.upgrade(_alembic_config(connection), "0010")

        for old_id, new_id, _, new_name in _MODULE_TYPES:
            new_row = dict(connection.execute(text(
                "SELECT * FROM module_types WHERE id = :id"
            ), {"id": new_id}).mappings().one())
            assert new_row["name"] == new_name
            assert connection.execute(text(
                "SELECT count(*) FROM module_types WHERE id = :id"
            ), {"id": old_id}).scalar_one() == 0
            expected_row = existing_copy if old_id == "copy_file" else source_rows[old_id]
            expected_row = {**expected_row, "id": new_id, "name": new_name}
            assert new_row == expected_row

        module_rows = connection.execute(text(
            "SELECT id, type_id, name FROM workflow_modules ORDER BY id"
        )).mappings().all()
        modules = {row["id"]: dict(row) for row in module_rows}
        for old_id, new_id, _, new_name in _MODULE_TYPES:
            assert modules[f"standard-{old_id}"] == {
                "id": f"standard-{old_id}", "type_id": new_id, "name": new_name,
            }
            assert modules[f"custom-{old_id}"]["type_id"] == new_id
            assert modules[f"custom-{old_id}"]["name"] == "My custom label"
            assert connection.execute(text(
                "SELECT module_type_id FROM presets WHERE id = :id"
            ), {"id": f"preset-{old_id}"}).scalar_one() == new_id
            assert connection.execute(text(
                "SELECT type_id FROM jobs WHERE id = :id"
            ), {"id": f"job-{old_id}"}).scalar_one() == new_id

        to_new = {old_id: new_id for old_id, new_id, _, _ in _MODULE_TYPES}
        worker = connection.execute(text(
            "SELECT capabilities, skills FROM workers WHERE id = 'migration-0010-worker'"
        )).mappings().one()
        expected_capabilities = _replace_ids(capabilities, to_new)
        expected_skills = _replace_ids(skills, to_new)
        assert worker["capabilities"] == expected_capabilities
        assert worker["skills"] == expected_skills

        command.downgrade(_alembic_config(connection), "0009")

        to_old = {new_id: old_id for old_id, new_id, _, _ in _MODULE_TYPES}
        for old_id, new_id, old_name, _ in _MODULE_TYPES:
            old_row = dict(connection.execute(text(
                "SELECT * FROM module_types WHERE id = :id"
            ), {"id": old_id}).mappings().one())
            expected_row = existing_copy if old_id == "copy_file" else source_rows[old_id]
            assert old_row == {**expected_row, "id": old_id, "name": old_name}
            assert connection.execute(text(
                "SELECT count(*) FROM module_types WHERE id = :id"
            ), {"id": new_id}).scalar_one() == 0
            assert connection.execute(text(
                "SELECT type_id, name FROM workflow_modules WHERE id = :id"
            ), {"id": f"standard-{old_id}"}).mappings().one() == {
                "type_id": old_id, "name": old_name,
            }
            assert connection.execute(text(
                "SELECT name FROM workflow_modules WHERE id = :id"
            ), {"id": f"custom-{old_id}"}).scalar_one() == "My custom label"
            assert connection.execute(text(
                "SELECT module_type_id FROM presets WHERE id = :id"
            ), {"id": f"preset-{old_id}"}).scalar_one() == old_id
            assert connection.execute(text(
                "SELECT type_id FROM jobs WHERE id = :id"
            ), {"id": f"job-{old_id}"}).scalar_one() == old_id

        worker = connection.execute(text(
            "SELECT capabilities, skills FROM workers WHERE id = 'migration-0010-worker'"
        )).mappings().one()
        assert worker["capabilities"] == _replace_ids(expected_capabilities, to_old)
        assert worker["skills"] == _replace_ids(expected_skills, to_old)

        command.upgrade(_alembic_config(connection), "0010")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0010"


def test_upgrade_ignores_new_type_without_legacy_row(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0009")
        _insert_module_type(connection, "analyse", "Catalog-provided name", "catalog")
        command.upgrade(_alembic_config(connection), "0010")
        row = connection.execute(text(
            "SELECT id, name FROM module_types WHERE id = 'analyse'"
        )).mappings().one()
        assert dict(row) == {"id": "analyse", "name": "Catalog-provided name"}

def test_target_standard_preset_wins_without_deleting_presets(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0009")
        _insert_module_type(connection, "qc", "QC", "source-qc")
        _insert_module_type(connection, "analyse", "Analyse", "target-analyse")
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, is_standard) VALUES "
            "('source-standard', 'Standard', 'qc', true), "
            "('target-standard', 'Standard', 'analyse', true)"
        ))

        command.upgrade(_alembic_config(connection), "0010")

        presets_after_upgrade = connection.execute(text(
            "SELECT id, module_type_id, is_standard FROM presets "
            "WHERE id IN ('source-standard', 'target-standard') ORDER BY id"
        )).mappings().all()
        standard_count_after_upgrade = connection.execute(text(
            "SELECT count(*) FROM presets WHERE module_type_id = 'analyse' AND is_standard"
        )).scalar_one()

        _insert_module_type(connection, "qc", "QC", "downgrade-target-qc")
        connection.execute(text(
            "INSERT INTO presets (id, name, module_type_id, is_standard) "
            "VALUES ('downgrade-target-standard', 'Standard', 'qc', true)"
        ))
        command.downgrade(_alembic_config(connection), "0009")

        presets_after_downgrade = connection.execute(text(
            "SELECT id, module_type_id, is_standard FROM presets "
            "WHERE id IN ('source-standard', 'target-standard', 'downgrade-target-standard') "
            "ORDER BY id"
        )).mappings().all()
        standard_count_after_downgrade = connection.execute(text(
            "SELECT count(*) FROM presets WHERE module_type_id = 'qc' AND is_standard"
        )).scalar_one()

    assert [dict(preset) for preset in presets_after_upgrade] == [
        {"id": "source-standard", "module_type_id": "analyse", "is_standard": False},
        {"id": "target-standard", "module_type_id": "analyse", "is_standard": True},
    ]
    assert len(presets_after_upgrade) == 2
    assert standard_count_after_upgrade == 1
    assert [dict(preset) for preset in presets_after_downgrade] == [
        {"id": "downgrade-target-standard", "module_type_id": "qc", "is_standard": True},
        {"id": "source-standard", "module_type_id": "qc", "is_standard": False},
        {"id": "target-standard", "module_type_id": "qc", "is_standard": False},
    ]
    assert len(presets_after_downgrade) == 3
    assert standard_count_after_downgrade == 1
