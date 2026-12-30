"""Create emergency authentication codes for configured administrators."""

# IMPORTS
import argparse
import sys
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from marathon.server.auth.codes import create_admin_code, create_test_dummy_code
from marathon.server.config import (
    AuthConfig,
    ConfigError,
    default_config_file,
    load_server_config,
    pg_password_file,
)
from marathon.server.db.engine import create_db_engine, read_password
from marathon.server.db.settings_writes import get_proxy_config


# CONFIG
app_name = "marathon-auth"
app_version = "2.0.0"


# FUNC


# MAIN
def main(
    argv: list[str] | None = None,
    config_file: Path = default_config_file,
    engine: Engine | None = None,
) -> int:
    """Create and print a one-time admin code; return the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m marathon.server.auth")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("admin-code", help="Admin-Code für das Konto „Server“ ausgeben")
    subparsers.add_parser("test-dummy-code", help="Anmeldecode für das Test-Dummy-Konto ausgeben")
    arguments = parser.parse_args(argv)

    owned_engine = None
    try:
        server_config = load_server_config(config_file)
        active_engine = engine
        if active_engine is None:
            active_engine = create_db_engine(server_config.database, read_password(pg_password_file))
            owned_engine = active_engine
        with active_engine.begin() as connection:
            if arguments.command == "admin-code":
                code = create_admin_code(connection, AuthConfig())
                code_label = "Admin-Code"
                query = "admin-code"
            else:
                code = create_test_dummy_code(connection, AuthConfig())
                code_label = "Test-Dummy-Code"
                query = "test-dummy"
            public_url = get_proxy_config(connection).public_url.rstrip("/")
    except ConfigError as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    except OperationalError:
        print("Fehler: Datenbank nicht erreichbar – zuerst python run.py starten", file=sys.stderr)
        return 1
    finally:
        if owned_engine is not None:
            owned_engine.dispose()

    print(
        f"{code_label}: {code} (gültig {AuthConfig().code_ttl_minutes} Minuten) "
        f"– anmelden unter {public_url}/login?{query}"
    )
    return 0


# EXEC
if __name__ == "__main__":
    sys.exit(main())
