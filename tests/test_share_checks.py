"""Worker share reachability persistence tests."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from api_worker_helpers import _worker
from marathon.server.db.share_checks import (
    expire_share_checks,
    open_share_checks,
    reachability,
    request_share_check,
)


def test_request_share_check_is_unique_and_open(db_engine):
    _worker(db_engine)
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    with db_engine.begin() as connection:
        assert request_share_check(connection, "worker-1", r"\\server\share", "/mnt/share", now) is True
        assert request_share_check(connection, "worker-1", r"\\server\share", "/mnt/share", now) is False
        rows = connection.execute(
            text("SELECT path, include_files, expires_at, purpose, share_key FROM worker_fs_requests")
        ).mappings().all()
        assert len(rows) == 1
        assert rows[0]["path"] == "/mnt/share"
        assert rows[0]["include_files"] is False
        assert rows[0]["expires_at"] == now + timedelta(seconds=10)
        assert rows[0]["purpose"] == "share_check"
        assert rows[0]["share_key"] == r"\\server\share"
        assert open_share_checks(connection) == {("worker-1", r"\\server\share")}


def test_reachability_ignores_expired_entries(db_engine):
    _worker(db_engine)
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO worker_share_reachability "
                 "(worker_id, share_key, reachable, checked_at, expires_at) "
                 "VALUES ('worker-1', 'active', true, :now, :active_expiry), "
                 "('worker-1', 'boundary', false, :now, :now), "
                 "('worker-1', 'expired', true, :now, :expired_expiry)"),
            {"now": now, "active_expiry": now + timedelta(seconds=1),
             "expired_expiry": now - timedelta(seconds=1)},
        )
        assert reachability(connection, now) == {("worker-1", "active"): True}


def test_expire_share_checks_marks_only_deadlines_reached(db_engine):
    _worker(db_engine)
    now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    with db_engine.begin() as connection:
        assert request_share_check(connection, "worker-1", "expired", "/mnt/expired", now)
        assert request_share_check(connection, "worker-1", "pending", "/mnt/pending", now)
        connection.execute(
            text("UPDATE worker_fs_requests SET expires_at = :expires_at "
                 "WHERE share_key = 'expired'"),
            {"expires_at": now},
        )
        connection.execute(
            text("UPDATE worker_fs_requests SET expires_at = :expires_at "
                 "WHERE share_key = 'pending'"),
            {"expires_at": now + timedelta(seconds=1)},
        )

        assert expire_share_checks(connection, now) == 1
        assert open_share_checks(connection) == {("worker-1", "pending")}
        assert expire_share_checks(connection, now + timedelta(seconds=1)) == 1
        assert open_share_checks(connection) == set()
        assert reachability(connection, now + timedelta(seconds=1)) == {
            ("worker-1", "expired"): False,
            ("worker-1", "pending"): False,
        }
        expiries = connection.execute(
            text("SELECT share_key, expires_at FROM worker_share_reachability")
        ).all()
        assert dict(expiries) == {
            "expired": now + timedelta(seconds=300),
            "pending": now + timedelta(seconds=301),
        }
