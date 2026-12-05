"""Manage the Marathon database with Alembic."""

# IMPORTS
import argparse
import json
import sys
from pathlib import Path

from sqlalchemy.exc import OperationalError

from marathon.server.config import ConfigError, default_config_file, load_server_config, pg_password_file
from marathon.server.db.dump import DumpError, export_database, import_database
from marathon.server.db.engine import create_db_engine, ensure_database, read_password, upgrade_database
from marathon.server.db.seed import seed_defaults
from marathon.server.db.settings_writes import get_proxy_config


# CONFIG
app_name = "marathon-database"
app_version = "2.0.0"


# FUNC
def main(
    argv: list[str] | None = None,
    config_file: Path = default_config_file,
    password_file: Path = pg_password_file,
) -> int:
    """Run a database subcommand and return its process exit code."""
    parser = argparse.ArgumentParser(prog="python -m marathon.server.db")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("upgrade", help="Datenbank bis zur neuesten Migration aktualisieren")
    subparsers.add_parser("proxy-info", help="Gespeicherte öffentliche Server-Adresse ausgeben")
    export_parser = subparsers.add_parser("export", help="Datenbank exportieren")
    export_parser.add_argument("file", help="Zieldatei für den Datenbank-Export")
    import_parser = subparsers.add_parser("import", help="Datenbank aus einer Datei importieren")
    import_parser.add_argument("file", help="Datenbank-Exportdatei")
    arguments = parser.parse_args(argv)

    try:
        server_config = load_server_config(config_file)
        password = read_password(password_file)
        if arguments.command == "proxy-info":
            engine = create_db_engine(server_config.database, password)
            try:
                with engine.connect() as connection:
                    proxy = get_proxy_config(connection)
            finally:
                engine.dispose()
            print(json.dumps({"public_url": proxy.public_url, "builtin": proxy.builtin}, ensure_ascii=False))
            return 0
        if arguments.command in {"export", "import"}:
            engine = create_db_engine(server_config.database, password)
            try:
                if arguments.command == "export":
                    manifest = export_database(engine, Path(arguments.file))
                else:
                    revision = import_database(engine, Path(arguments.file))
            finally:
                engine.dispose()
            if arguments.command == "export":
                print(f"Datenbank exportiert: {arguments.file} ({len(manifest['tables'])} Tabellen)")
            else:
                print(f"Datenbank importiert (Revision {revision})")
            return 0
        ensure_database(server_config.database, password)
        engine = create_db_engine(server_config.database, password)
        try:
            revision = upgrade_database(engine)
            with engine.begin() as connection:
                seed_defaults(connection, server_config)
        finally:
            engine.dispose()
    except ConfigError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    except DumpError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    except OperationalError as error:
        cause = str(error.orig).splitlines()[0] if str(error.orig) else str(error).splitlines()[0]
        if "password" in locals():
            cause = cause.replace(password, "[geschützt]")
        database_config = server_config.database
        print(
            f"Fehler: Datenbank nicht erreichbar ({database_config.host}:{database_config.port}): {cause}",
            file=sys.stderr,
        )
        return 1
    except Exception as error:
        if arguments.command not in {"export", "import"}:
            raise
        message = str(error)
        if "password" in locals():
            message = message.replace(password, "[geschützt]")
        print(f"Fehler: {message}", file=sys.stderr)
        return 1

    if arguments.command == "upgrade":
        print(f"Datenbank {server_config.database.name} aktuell (Revision {revision})")
        return 0
    return 2


# EXEC
if __name__ == "__main__":
    sys.exit(main())
