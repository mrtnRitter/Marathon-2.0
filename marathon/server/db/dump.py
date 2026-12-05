"""Stream PostgreSQL database exports without PostgreSQL command-line tools."""

# IMPORTS
import json
import os
import re
import zipfile
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from marathon.server.db.engine import migrations_dir


# CONFIG
_block_size = 1024 * 1024
_format_version = 1
_dump_kind = "marathon-db"


# EXCEPTIONS
class DumpError(Exception):
    """A database dump is invalid or incompatible with this Marathon version."""


class DumpCancelled(DumpError):
    """The caller requested cancellation while exporting the database."""


# FUNC
def _check_stop(should_stop: Callable[[], bool] | None) -> None:
    if should_stop is not None and should_stop():
        raise DumpCancelled("Export abgebrochen")


def _table_columns(connection: Connection) -> dict[str, list[str]]:
    rows = connection.execute(
        text(
            "SELECT tables.table_name, columns.column_name "
            "FROM information_schema.tables AS tables "
            "JOIN information_schema.columns AS columns "
            "ON columns.table_schema = tables.table_schema "
            "AND columns.table_name = tables.table_name "
            "WHERE tables.table_schema = 'public' AND tables.table_type = 'BASE TABLE' "
            "AND tables.table_name <> 'alembic_version' AND columns.is_generated = 'NEVER' "
            "ORDER BY tables.table_name, columns.ordinal_position"
        )
    ).all()
    result: dict[str, list[str]] = defaultdict(list)
    for table_name, column_name in rows:
        result[table_name].append(column_name)
    return dict(result)


def _sequence_values(connection: Connection, raw_connection: Any) -> list[dict[str, Any]]:
    rows = connection.execute(
        text(
            "SELECT sequencename, start_value, last_value FROM pg_sequences "
            "WHERE schemaname = 'public' ORDER BY sequencename"
        )
    ).all()
    result = []
    with raw_connection.cursor() as cursor:
        for name, start_value, last_value in rows:
            if last_value is None:
                value, is_called = start_value, False
            else:
                cursor.execute(
                    sql.SQL("SELECT last_value, is_called FROM {}")
                    .format(sql.Identifier("public", name))
                )
                value, is_called = cursor.fetchone()
            result.append({"name": name, "last_value": value, "is_called": is_called})
    return result


def _copy_query(table_name: str, columns: list[str], direction: str) -> sql.Composed:
    identifiers = sql.SQL(", ").join(sql.Identifier(column) for column in columns)
    if direction == "out":
        return sql.SQL("COPY {} ({}) TO STDOUT").format(
            sql.Identifier("public", table_name), identifiers
        )
    return sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier("public", table_name), identifiers
    )


def export_database(
    engine: Engine,
    path: Path,
    should_stop: Callable[[], bool] | None = None,
) -> dict:
    """Write a consistent, streaming ZIP dump and return its manifest."""
    path = Path(path)
    part_path = path.with_name(f"{path.name}.part")
    try:
        _check_stop(should_stop)
        with engine.connect() as connection:
            connection = connection.execution_options(isolation_level="REPEATABLE READ")
            with connection.begin():
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                table_columns = _table_columns(connection)
                raw_connection = connection.connection.driver_connection
                sequence_values = _sequence_values(connection, raw_connection)
                manifest = {
                    "format": _format_version,
                    "kind": _dump_kind,
                    "revision": connection.execute(
                        text("SELECT version_num FROM public.alembic_version")
                    ).scalar_one(),
                    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "tables": [],
                    "sequences": sequence_values,
                }
                with zipfile.ZipFile(part_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    with raw_connection.cursor() as cursor:
                        for table_name, columns in table_columns.items():
                            _check_stop(should_stop)
                            entry_name = f"tables/{table_name}.copy"
                            row_count = 0
                            with archive.open(entry_name, "w", force_zip64=True) as entry:
                                with cursor.copy(_copy_query(table_name, columns, "out")) as copy:
                                    while True:
                                        _check_stop(should_stop)
                                        block = copy.read()
                                        if not block:
                                            break
                                        for offset in range(0, len(block), _block_size):
                                            _check_stop(should_stop)
                                            chunk = block[offset : offset + _block_size]
                                            entry.write(chunk)
                                            row_count += chunk.count(b"\n")
                            manifest["tables"].append(
                                {
                                    "name": table_name,
                                    "columns": columns,
                                    "rows": row_count,
                                    "file": entry_name,
                                }
                            )
                    archive.writestr(
                        "manifest.json",
                        json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                    )
                _check_stop(should_stop)
        os.replace(part_path, path)
        return manifest
    except BaseException:
        part_path.unlink(missing_ok=True)
        raise


def _validate_manifest(archive: zipfile.ZipFile) -> tuple[dict[str, Any], set[str]]:
    try:
        names = archive.namelist()
        if len(names) != len(set(names)) or "manifest.json" not in names:
            raise ValueError
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        if (
            not isinstance(manifest, dict)
            or not isinstance(manifest.get("format"), int)
            or isinstance(manifest.get("format"), bool)
            or manifest.get("format") != _format_version
            or manifest.get("kind") != _dump_kind
            or not isinstance(manifest.get("revision"), str)
            or not isinstance(manifest.get("created_at"), str)
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", manifest["created_at"])
            or not isinstance(manifest.get("tables"), list)
            or not isinstance(manifest.get("sequences"), list)
        ):
            raise ValueError
        datetime.strptime(manifest["created_at"], "%Y-%m-%dT%H:%M:%SZ")
        table_names = set()
        files = set()
        for table in manifest["tables"]:
            if (
                not isinstance(table, dict)
                or not isinstance(table.get("name"), str)
                or not isinstance(table.get("columns"), list)
                or not table["columns"]
                or not all(isinstance(column, str) for column in table["columns"])
                or not isinstance(table.get("rows"), int)
                or isinstance(table["rows"], bool)
                or table["rows"] < 0
                or table.get("file") != f"tables/{table['name']}.copy"
                or table["name"] in table_names
            ):
                raise ValueError
            table_names.add(table["name"])
            files.add(table["file"])
        sequence_names = set()
        for sequence in manifest["sequences"]:
            if (
                not isinstance(sequence, dict)
                or not isinstance(sequence.get("name"), str)
                or not isinstance(sequence.get("last_value"), int)
                or not isinstance(sequence.get("is_called"), bool)
                or sequence["name"] in sequence_names
            ):
                raise ValueError
            sequence_names.add(sequence["name"])
        if not files.issubset(names):
            raise ValueError
        return manifest, files
    except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError, zipfile.BadZipFile) as error:
        raise DumpError("Keine Marathon-Datenbank-Datei") from error


def _known_revision(revision: str) -> bool:
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    try:
        return ScriptDirectory.from_config(config).get_revision(revision) is not None
    except CommandError:
        return False


def _run_revision(connection: Connection, revision: str) -> None:
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    command.upgrade(config, revision)


def _validate_schema(connection: Connection, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    actual = _table_columns(connection)
    expected = {table["name"]: table["columns"] for table in manifest["tables"]}
    for table_name in sorted(actual.keys() | expected.keys()):
        if actual.get(table_name) != expected.get(table_name):
            raise DumpError(
                f"Export passt nicht zum Datenbankstand {manifest['revision']}: {table_name}"
            )
    return sorted(manifest["tables"], key=lambda table: table["name"])


def _load_table(archive: zipfile.ZipFile, table: dict[str, Any], cursor: Any) -> None:
    with archive.open(table["file"], "r") as entry:
        with cursor.copy(_copy_query(table["name"], table["columns"], "in")) as copy:
            while block := entry.read(_block_size):
                copy.write(block)


def import_database(engine: Engine, path: Path) -> str:
    """Replace the database contents from a compatible streaming ZIP dump."""
    try:
        archive_context = zipfile.ZipFile(Path(path), "r")
    except (OSError, zipfile.BadZipFile) as error:
        raise DumpError("Keine Marathon-Datenbank-Datei") from error

    with archive_context as archive:
        manifest, _ = _validate_manifest(archive)
        revision = manifest["revision"]
        if not _known_revision(revision):
            raise DumpError(f"Datenbankstand {revision} ist dieser Version unbekannt")
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("DROP SCHEMA public CASCADE")
                connection.exec_driver_sql("CREATE SCHEMA public")
                _run_revision(connection, revision)
                tables = _validate_schema(connection, manifest)
                raw_connection = connection.connection.driver_connection
                with raw_connection.cursor() as cursor:
                    if tables:
                        quoted_tables = sql.SQL(", ").join(
                            sql.Identifier("public", table["name"]) for table in tables
                        )
                        cursor.execute(sql.SQL("TRUNCATE TABLE {}").format(quoted_tables))
                    connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
                    for table in tables:
                        _load_table(archive, table, cursor)
                    for sequence in manifest["sequences"]:
                        sequence_ref = sql.Identifier("public", sequence["name"]).as_string(raw_connection)
                        cursor.execute(
                            "SELECT setval(%s::regclass, %s, %s)",
                            (sequence_ref, sequence["last_value"], sequence["is_called"]),
                        )
            return revision
        except zipfile.BadZipFile as error:
            raise DumpError("Keine Marathon-Datenbank-Datei") from error
