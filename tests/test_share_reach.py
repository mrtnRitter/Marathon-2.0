"""Worker share reachability decision tests."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from api_worker_helpers import _worker
from marathon.common.path_ref import PathRef
from marathon.common.worker_paths import PathMapping
import marathon.server.engine.share_reach as share_reach
from marathon.server.engine.share_reach import (
    ReachContext,
    load_reach_context,
    needed_shares,
    request_missing_checks,
    unreached_share,
    worker_reach,
)


NOW = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
SHARE = r"\\srv\media"


def _add_worker(db_engine, worker_id: str, platform: str, *, mapped: bool = False) -> None:
    _worker(db_engine, worker_id)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET platform = :platform WHERE id = :worker_id"),
            {"platform": platform, "worker_id": worker_id},
        )
        if mapped:
            connection.execute(
                text(
                    "INSERT INTO worker_path_mappings "
                    "(worker_id, share, share_key, local, position) "
                    "VALUES (:worker_id, :share, :share_key, :local, 0)"
                ),
                {
                    "worker_id": worker_id,
                    "share": SHARE,
                    "share_key": SHARE.casefold(),
                    "local": "/mnt/media",
                },
            )


def _add_result(db_engine, worker_id: str, share: str, reachable: bool, expires_at: datetime) -> None:
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO worker_share_reachability "
                "(worker_id, share_key, reachable, checked_at, expires_at) "
                "VALUES (:worker_id, :share_key, :reachable, :now, :expires_at)"
            ),
            {
                "worker_id": worker_id,
                "share_key": share.casefold(),
                "reachable": reachable,
                "now": NOW,
                "expires_at": expires_at,
            },
        )


def test_windows_with_successful_result_is_reachable(db_engine):
    _add_worker(db_engine, "worker-win", "Windows")
    _add_result(db_engine, "worker-win", SHARE, True, NOW + timedelta(seconds=1))

    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)

    assert worker_reach(context, "worker-win", [SHARE]) == ("reachable", None)


def test_windows_without_result_requests_unc_path_once(db_engine):
    _add_worker(db_engine, "worker-win", "Windows")

    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)
        assert worker_reach(context, "worker-win", [SHARE]) == ("pending", SHARE)
        request_missing_checks(connection, context, "worker-win", [SHARE], NOW)
        request_missing_checks(connection, context, "worker-win", [SHARE], NOW)
        rows = connection.execute(
            text("SELECT path, share_key FROM worker_fs_requests WHERE purpose = 'share_check'")
        ).mappings().all()

    assert len(rows) == 1
    assert rows[0]["path"] == SHARE
    assert rows[0]["share_key"] == SHARE.casefold()


def test_linux_without_mapping_is_unreachable_without_request(db_engine):
    _add_worker(db_engine, "worker-linux", "Linux")

    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)
        assert worker_reach(context, "worker-linux", [SHARE]) == ("unreachable", SHARE)
        request_missing_checks(connection, context, "worker-linux", [SHARE], NOW)
        count = connection.execute(
            text("SELECT COUNT(*) FROM worker_fs_requests WHERE purpose = 'share_check'")
        ).scalar_one()

    assert count == 0


def test_linux_with_mapping_requests_worker_path(db_engine):
    _add_worker(db_engine, "worker-linux", "Linux", mapped=True)

    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)
        assert worker_reach(context, "worker-linux", [SHARE]) == ("pending", SHARE)
        request_missing_checks(connection, context, "worker-linux", [SHARE], NOW)
        row = connection.execute(
            text("SELECT path FROM worker_fs_requests WHERE purpose = 'share_check'")
        ).one()

    assert row.path == "/mnt/media"


def test_false_result_is_unreachable(db_engine):
    _add_worker(db_engine, "worker-win", "Windows")
    _add_result(db_engine, "worker-win", SHARE, False, NOW + timedelta(seconds=1))

    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)

    assert worker_reach(context, "worker-win", [SHARE]) == ("unreachable", SHARE)


def test_expired_result_is_pending_and_can_be_requested(db_engine):
    _add_worker(db_engine, "worker-win", "Windows")
    _add_result(db_engine, "worker-win", SHARE, True, NOW - timedelta(seconds=1))

    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)
        assert context.results == {}
        assert worker_reach(context, "worker-win", [SHARE]) == ("pending", SHARE)
        request_missing_checks(connection, context, "worker-win", [SHARE], NOW)
        count = connection.execute(
            text("SELECT COUNT(*) FROM worker_fs_requests WHERE purpose = 'share_check'")
        ).scalar_one()

    assert count == 1


def test_needed_shares_preserves_order_skips_local_and_deduplicates(monkeypatch):
    path_refs = [
        ("local", PathRef("local", "worker-linux", "/local/input.mxf")),
        ("target", PathRef("network", None, r"\\srv\out\x")),
        ("duplicate", PathRef("network", None, r"\\SRV\OUT\other")),
    ]
    monkeypatch.setattr(share_reach, "module_path_refs", lambda _type_id, _settings: path_refs)

    result = needed_shares(
        "copy",
        {"target": r"\\srv\out\x"},
        {"path": r"\\SRV\Media\a.mxf"},
    )

    assert result == [r"\\SRV\Media", r"\\srv\out"]


def test_unreached_share_returns_first_missing_or_all_reached_shares():
    context = ReachContext(
        platforms={"worker-win": "Windows"},
        mappings={"worker-win": []},
        results={
            ("worker-win", r"\\srv\one".casefold()): True,
            ("worker-win", r"\\srv\two".casefold()): False,
            ("worker-win", r"\\srv\three".casefold()): True,
        },
        open_checks=set(),
    )
    shares = [r"\\srv\one", r"\\srv\two", r"\\srv\three"]

    assert unreached_share(context, ["worker-win"], shares) == shares[1]
    context.results[("worker-win", shares[1].casefold())] = True
    assert unreached_share(context, ["worker-win"], shares) == ", ".join(shares)


@pytest.mark.parametrize(
    ("worker_id", "platform", "automatic"),
    [("server-worker", "Linux", True), ("server-worker", "Windows", False), ("worker-linux", "Linux", False)],
)
def test_load_reach_context_appends_automatic_mapping_only_for_linux_server_worker(
    db_engine, worker_id, platform, automatic,
):
    _add_worker(db_engine, worker_id, platform, mapped=True)
    with db_engine.connect() as connection:
        context = load_reach_context(connection, NOW)

    expected = [PathMapping(SHARE, "/mnt/media")]
    if automatic:
        expected.append(PathMapping("*", "/mnt/marathon"))
    assert context.mappings[worker_id] == expected


def test_linux_server_worker_requests_automatic_path_and_reaches_share_after_success(db_engine):
    worker_id = "server-worker"
    _add_worker(db_engine, worker_id, "Linux")
    with db_engine.begin() as connection:
        context = load_reach_context(connection, NOW)
        assert worker_reach(context, worker_id, [SHARE]) == ("pending", SHARE)
        request_missing_checks(connection, context, worker_id, [SHARE], NOW)
        row = connection.execute(
            text("SELECT worker_id, share_key, path FROM worker_fs_requests WHERE purpose = 'share_check'")
        ).one()
        assert tuple(row) == (worker_id, SHARE.casefold(), "/mnt/marathon/srv/media")

    _add_result(db_engine, worker_id, SHARE, True, NOW + timedelta(seconds=1))
    with db_engine.connect() as connection:
        context = load_reach_context(connection, NOW)
    assert worker_reach(context, worker_id, [SHARE]) == ("reachable", None)
