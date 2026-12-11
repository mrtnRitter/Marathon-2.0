"""Tests for worker path mapping migration."""

# IMPORTS
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
import pytest

from marathon.server.db.engine import migrations_dir


# FUNC
def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def _table_shape(connection, table):
    inspector = inspect(connection)
    columns = tuple(sorted(
        (
            column["name"], str(column["type"]), column["nullable"], column["default"],
            column.get("identity"),
        )
        for column in inspector.get_columns(table)
    ))
    indexes = tuple(sorted(
        (index["name"], tuple(index["column_names"]), index["unique"])
        for index in inspector.get_indexes(table)
    ))
    checks = tuple(sorted(
        (check["name"], check["sqltext"])
        for check in inspector.get_check_constraints(table)
    ))
    unique_constraints = tuple(sorted(
        (constraint["name"], tuple(constraint["column_names"]))
        for constraint in inspector.get_unique_constraints(table)
    ))
    primary_key = tuple(inspector.get_pk_constraint(table)["constrained_columns"])
    foreign_keys = tuple(sorted(
        (
            tuple(foreign_key["constrained_columns"]),
            foreign_key["referred_table"],
            tuple(foreign_key["referred_columns"]),
            (foreign_key.get("options") or {}).get("ondelete"),
        )
        for foreign_key in inspector.get_foreign_keys(table)
    ))
    return columns, indexes, checks, unique_constraints, primary_key, foreign_keys


def test_upgrade_downgrade_worker_paths(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(_alembic_config(connection), "0008")
        before_tables = set(inspect(connection).get_table_names())
        before = {
            table: _table_shape(connection, table)
            for table in ("workers", "worker_fs_requests")
        }
        connection.execute(text(
            "INSERT INTO workers (id, name, status) "
            "VALUES ('migration-0009-worker', 'Worker', 'ready')"
        ))
        connection.execute(text(
            "INSERT INTO worker_fs_requests "
            "(id, worker_id, path, include_files, expires_at) "
            "VALUES ('old-fs-request', 'migration-0009-worker', '/old', false, now())"
        ))

        command.upgrade(_alembic_config(connection), "0009")

        inspector = inspect(connection)
        worker_columns = {column["name"]: column for column in inspector.get_columns("workers")}
        assert worker_columns["platform"]["nullable"] is False
        assert worker_columns["platform"]["default"] == "''::text"
        assert connection.execute(text(
            "SELECT platform FROM workers WHERE id = 'migration-0009-worker'"
        )).scalar_one() == ""
        request_columns = {
            column["name"]: column for column in inspector.get_columns("worker_fs_requests")
        }
        assert request_columns["purpose"]["nullable"] is False
        assert request_columns["purpose"]["default"] == "'listing'::text"
        assert request_columns["share_key"]["nullable"] is True
        assert connection.execute(text(
            "SELECT purpose, share_key FROM worker_fs_requests WHERE id = 'old-fs-request'"
        )).one() == ("listing", None)

        for table, expected_pk in (
            ("worker_path_mappings", ["worker_id", "share_key"]),
            ("worker_share_reachability", ["worker_id", "share_key"]),
        ):
            assert inspector.get_pk_constraint(table)["constrained_columns"] == expected_pk
            foreign_key = inspector.get_foreign_keys(table)[0]
            assert foreign_key["constrained_columns"] == ["worker_id"]
            assert foreign_key["referred_table"] == "workers"
            assert foreign_key["options"]["ondelete"] == "CASCADE"

        checks = {
            item["name"]: item["sqltext"]
            for item in inspector.get_check_constraints("worker_fs_requests")
        }
        assert "ck_worker_fs_requests_purpose" in checks
        assert all(purpose in checks["ck_worker_fs_requests_purpose"] for purpose in (
            "listing", "share_check",
        ))
        indexes = {
            index["name"]: index for index in inspector.get_indexes("worker_fs_requests")
        }
        assert indexes["uq_worker_fs_requests_share_check"]["unique"] is True

        connection.execute(text(
            "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
            "VALUES ('migration-0009-worker', '\\\\server\\share', '\\\\server\\share', '/mnt/share', 0)"
        ))
        connection.execute(text(
            "INSERT INTO worker_share_reachability "
            "(worker_id, share_key, reachable, checked_at, expires_at) "
            "VALUES ('migration-0009-worker', '\\\\server\\share', true, now(), now())"
        ))

        with pytest.raises(IntegrityError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO worker_fs_requests "
                    "(id, worker_id, path, include_files, expires_at, purpose) "
                    "VALUES ('invalid-purpose', 'migration-0009-worker', '/invalid', false, now(), 'x')"
                ))

        connection.execute(text(
            "INSERT INTO worker_fs_requests "
            "(id, worker_id, path, include_files, expires_at, purpose, share_key) "
            "VALUES ('share-check-one', 'migration-0009-worker', '/share', false, now(), "
            "'share_check', '\\\\server\\share')"
        ))
        with pytest.raises(IntegrityError):
            with connection.begin_nested():
                connection.execute(text(
                    "INSERT INTO worker_fs_requests "
                    "(id, worker_id, path, include_files, expires_at, purpose, share_key) "
                    "VALUES ('share-check-two', 'migration-0009-worker', '/share', false, now(), "
                    "'share_check', '\\\\server\\share')"
                ))
        connection.execute(text(
            "INSERT INTO worker_fs_requests "
            "(id, worker_id, path, include_files, expires_at, purpose, share_key) "
            "VALUES ('listing-one', 'migration-0009-worker', '/share', false, now(), "
            "'listing', '\\\\server\\share'), "
            "('listing-two', 'migration-0009-worker', '/share', false, now(), "
            "'listing', '\\\\server\\share')"
        ))

        connection.execute(text(
            "INSERT INTO workers (id, name, status) "
            "VALUES ('migration-0009-cascade', 'Cascade', 'ready')"
        ))
        connection.execute(text(
            "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
            "VALUES ('migration-0009-cascade', '\\\\server\\cascade', '\\\\server\\cascade', '/mnt/cascade', 0)"
        ))
        connection.execute(text(
            "INSERT INTO worker_share_reachability "
            "(worker_id, share_key, reachable, checked_at, expires_at) "
            "VALUES ('migration-0009-cascade', '\\\\server\\cascade', false, now(), now())"
        ))
        connection.execute(text("DELETE FROM workers WHERE id = 'migration-0009-cascade'"))
        for table in ("worker_path_mappings", "worker_share_reachability"):
            assert connection.execute(text(
                f"SELECT count(*) FROM {table} WHERE worker_id = 'migration-0009-cascade'"
            )).scalar_one() == 0

        command.downgrade(_alembic_config(connection), "0008")

        inspector = inspect(connection)
        assert set(inspector.get_table_names()) == before_tables
        assert "worker_path_mappings" not in inspector.get_table_names()
        assert "worker_share_reachability" not in inspector.get_table_names()
        assert "platform" not in {column["name"] for column in inspector.get_columns("workers")}
        request_columns = {column["name"] for column in inspector.get_columns("worker_fs_requests")}
        assert "purpose" not in request_columns
        assert "share_key" not in request_columns
        assert "uq_worker_fs_requests_share_check" not in {
            index["name"] for index in inspector.get_indexes("worker_fs_requests")
        }
        assert {
            table: _table_shape(connection, table)
            for table in ("workers", "worker_fs_requests")
        } == before
