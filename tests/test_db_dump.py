"""Tests for streaming database export and import."""

# IMPORTS
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from psycopg import Error as PsycopgError
from sqlalchemy import inspect, text

from marathon.server.db.dump import DumpCancelled, DumpError, export_database, import_database
from marathon.server.db.engine import create_db_engine, migrations_dir
from marathon.server.db.__main__ import main


# FUNC
def _insert_dump_rows(engine) -> tuple[str, datetime, int]:
    stamp = datetime(2025, 4, 5, 6, 7, 8, tzinfo=timezone.utc)
    message = "Grüße\tWelt\nPfad\\Datei"
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (id, email, display_name, role, external_subject, created_at) "
                "VALUES ('dump-user', 'dump@example.test', :message, 'user', NULL, :stamp)"
            ),
            {"message": message, "stamp": stamp},
        )
        connection.execute(
            text("INSERT INTO settings (key, value, updated_at) VALUES ('dump-json', :value, :stamp)"),
            {"value": json.dumps({"text": message, "items": [1, None, "ä"]}), "stamp": stamp},
        )
        connection.execute(text(
            "INSERT INTO module_types (id, name, category, icon, description, has_input, outputs, settings, sort_order) "
            "VALUES ('dump-module', 'Dump', 'Test', 'box', '', false, '[]'::jsonb, '[]'::jsonb, 0)"
        ))
        connection.execute(
            text(
                'INSERT INTO profiles (id, module_type_id, kind, name, owner_user_id, "values", revision) '
                "VALUES ('dump-profile', 'dump-module', 'test', 'Dump profile', 'dump-user', CAST(:values AS jsonb), 2)"
            ),
            {"values": json.dumps({"value": 1})},
        )
        connection.execute(
            text(
                'INSERT INTO profile_revisions (profile_id, revision, name, "values") VALUES '
                "('dump-profile', 1, 'Dump profile', CAST(:old_values AS jsonb)), "
                "('dump-profile', 2, 'Dump profile', CAST(:values AS jsonb))"
            ),
            {"old_values": json.dumps({"value": 0}), "values": json.dumps({"value": 1})},
        )
        connection.execute(
            text("INSERT INTO object_events (object_type, object_id, actor_name, text) "
                 "VALUES ('workflow', 'dump-workflow', 'Test', 'eins'), "
                 "('workflow', 'dump-workflow', 'Test', 'zwei')")
        )
        maximum = connection.execute(text("SELECT max(id) FROM object_events")).scalar_one()
    return message, stamp, maximum


def _rewrite_manifest(source: Path, destination: Path, update) -> None:
    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(files["manifest.json"])
    update(manifest)
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def test_export_import_round_trip_and_remove_extra_table(db_engine, tmp_path: Path):
    message, stamp, maximum = _insert_dump_rows(db_engine)
    path = tmp_path / "database.zip"

    manifest = export_database(db_engine, path)
    assert manifest["format"] == 1
    assert manifest["kind"] == "marathon-db"
    assert [table["name"] for table in manifest["tables"]] == sorted(
        table["name"] for table in manifest["tables"]
    )
    exported_tables = {table["name"]: table for table in manifest["tables"]}
    assert {"module_type_id", "settings", "locked_keys", "revision"} <= set(
        exported_tables["presets"]["columns"]
    )
    assert "outputs_from" in exported_tables["module_types"]["columns"]
    assert {"parent_asset_id", "origin_module_id", "origin_output_id"} <= set(
        exported_tables["assets"]["columns"]
    )
    assert {"preset_id", "revision", "settings", "locked_keys", "created_at"} <= set(
        exported_tables["preset_revisions"]["columns"]
    )
    assert {"id", "module_type_id", "kind", "name", "owner_user_id", "values", "revision"} <= set(
        exported_tables["profiles"]["columns"]
    )
    assert {"profile_id", "revision", "name", "values", "created_at"} <= set(
        exported_tables["profile_revisions"]["columns"]
    )

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE users SET display_name = 'changed' WHERE id = 'dump-user'"))
        connection.execute(text("DELETE FROM settings WHERE key = 'dump-json'"))
        connection.execute(text("DELETE FROM profiles WHERE id = 'dump-profile'"))
        connection.execute(text("CREATE TABLE dump_extra (value TEXT)"))
        connection.execute(text("INSERT INTO dump_extra VALUES ('extra')"))

    assert import_database(db_engine, path) == manifest["revision"]
    assert "dump_extra" not in inspect(db_engine).get_table_names()
    with db_engine.begin() as connection:
        user = connection.execute(
            text("SELECT display_name, external_subject, created_at FROM users WHERE id = 'dump-user'")
        ).one()
        setting = connection.execute(
            text("SELECT value, updated_at FROM settings WHERE key = 'dump-json'")
        ).one()
        profile = connection.execute(
            text("SELECT \"values\", revision FROM profiles WHERE id = 'dump-profile'")
        ).one()
        profile_revision = connection.execute(
            text("SELECT \"values\" FROM profile_revisions WHERE profile_id = 'dump-profile' AND revision = 1")
        ).scalar_one()
        next_id = connection.execute(
            text("INSERT INTO object_events (object_type, object_id, actor_name, text) "
                 "VALUES ('workflow', 'dump-workflow', 'Test', 'drei') RETURNING id")
        ).scalar_one()
    assert user == (message, None, stamp)
    assert setting.value == {"text": message, "items": [1, None, "ä"]}
    assert setting.updated_at == stamp
    assert profile == ({"value": 1}, 2)
    assert profile_revision == {"value": 0}
    assert next_id > maximum


def test_import_0014_export_uses_legacy_schema(db_engine, tmp_path: Path):
    with db_engine.begin() as connection:
        config = Config()
        config.set_main_option("script_location", str(migrations_dir))
        config.attributes["connection"] = connection
        command.downgrade(config, "0014")
        connection.execute(
            text("INSERT INTO users (id, email, role) VALUES ('legacy-user', 'legacy@example.test', 'user')")
        )
        connection.execute(
            text(
                "INSERT INTO sessions (id, user_id, token_hash, expires_at, last_seen_at, user_agent) "
                "VALUES ('legacy-session', 'legacy-user', :token_hash, now() + interval '1 day', now(), 'legacy-agent')"
            ),
            {"token_hash": "b" * 64},
        )

    path = tmp_path / "legacy-0014.zip"
    manifest = export_database(db_engine, path)
    assert manifest["revision"] == "0014"
    assert import_database(db_engine, path) == "0014"
    assert "device_label" not in {column["name"] for column in inspect(db_engine).get_columns("sessions")}
    with db_engine.connect() as connection:
        assert connection.execute(
            text("SELECT user_agent FROM sessions WHERE id = 'legacy-session'")
        ).scalar_one() == "legacy-agent"


def test_unknown_revision_and_column_mismatch_leave_database_unchanged(db_engine, tmp_path: Path):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO settings (key, value) VALUES ('keep', '{\"safe\": true}')"))
    path = tmp_path / "database.zip"
    export_database(db_engine, path)

    unknown = tmp_path / "unknown.zip"
    _rewrite_manifest(path, unknown, lambda manifest: manifest.update(revision="9999"))
    with pytest.raises(DumpError, match="Datenbankstand 9999 ist dieser Version unbekannt"):
        import_database(db_engine, unknown)
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT value FROM settings WHERE key = 'keep'")).scalar_one() == {"safe": True}

    mismatch = tmp_path / "mismatch.zip"
    def add_unknown_column(manifest):
        settings = next(table for table in manifest["tables"] if table["name"] == "settings")
        settings["columns"].append("unknown_column")
    _rewrite_manifest(path, mismatch, add_unknown_column)
    with pytest.raises(DumpError, match=r"Export passt nicht zum Datenbankstand 0017: settings"):
        import_database(db_engine, mismatch)
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT value FROM settings WHERE key = 'keep'")).scalar_one() == {"safe": True}


def test_import_copy_failure_rolls_back_schema_and_data(db_engine, tmp_path: Path):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO settings (key, value) VALUES ('keep', '{\"safe\": true}')"))
    source = tmp_path / "database.zip"
    export_database(db_engine, source)

    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(files["manifest.json"])
    settings_file = next(table["file"] for table in manifest["tables"] if table["name"] == "settings")
    files[settings_file] += b"malformed-copy-row\n"
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(broken, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)

    with pytest.raises(PsycopgError):
        import_database(db_engine, broken)

    assert "settings" in inspect(db_engine).get_table_names()
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT value FROM settings WHERE key = 'keep'")).scalar_one() == {"safe": True}
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0017"


def test_export_cancellation_removes_partial_file(db_engine, tmp_path: Path):
    path = tmp_path / "cancelled.zip"
    with pytest.raises(DumpCancelled, match="Export abgebrochen"):
        export_database(db_engine, path, should_stop=lambda: True)
    assert not path.exists()
    assert not Path(f"{path}.part").exists()


def test_export_failure_removes_partial_archive(db_engine, tmp_path: Path, monkeypatch):
    path = tmp_path / "failed.zip"

    def fail_manifest(*_args, **_kwargs):
        raise OSError("manifest write failed")

    monkeypatch.setattr(zipfile.ZipFile, "writestr", fail_manifest)
    with pytest.raises(OSError, match="manifest write failed"):
        export_database(db_engine, path)

    assert not path.exists()
    assert not Path(f"{path}.part").exists()


def test_cli_export_import_and_invalid_archive(db_engine, db_config, tmp_path: Path, monkeypatch, capsys):
    config, password = db_config
    import marathon.server.db.__main__ as db_cli

    monkeypatch.setattr(db_cli, "load_server_config", lambda _: type("ServerConfig", (), {"database": config})())
    monkeypatch.setattr(db_cli, "read_password", lambda _: password)
    monkeypatch.setattr(db_cli, "create_db_engine", lambda database, secret: create_db_engine(database, secret))
    source_message, _, _ = _insert_dump_rows(db_engine)
    archive = tmp_path / "cli.zip"

    assert main(["export", str(archive)]) == 0
    assert capsys.readouterr().out == f"Datenbank exportiert: {archive} (" + str(
        len(json.loads(zipfile.ZipFile(archive).read("manifest.json"))["tables"])
    ) + " Tabellen)\n"

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE users SET display_name = 'changed' WHERE id = 'dump-user'"))
    assert main(["import", str(archive)]) == 0
    assert capsys.readouterr().out == "Datenbank importiert (Revision 0017)\n"
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT display_name FROM users WHERE id = 'dump-user'")).scalar_one() == source_message

    invalid = tmp_path / "not-a-zip"
    invalid.write_text("no zip", encoding="utf-8")
    assert main(["import", str(invalid)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Fehler: Keine Marathon-Datenbank-Datei\n"
    with pytest.raises(DumpError, match="Keine Marathon-Datenbank-Datei"):
        import_database(db_engine, invalid)
