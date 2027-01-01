"""Engine tick integration for bounded asset retention cleanup."""

# IMPORTS
from datetime import datetime, timezone

from sqlalchemy import text

from marathon.server.config import EngineConfig
import marathon.server.engine.tick as tick


# CONFIG
_NOW = datetime(2025, 3, 4, 12, 0, tzinfo=timezone.utc)


# FUNC
def _record_step(connection, events, name: str, result: int = 0) -> int:
    transaction_id = connection.execute(text("SELECT txid_current()")).scalar_one()
    events.append((name, transaction_id))
    return result


def _patch_existing_steps(monkeypatch, events) -> None:
    steps = (
        ("fail_lost_workers", "lost", 0),
        ("expire_pickups", "expired", 0),
        ("finish_pausing", "paused", 0),
        ("finish_worker_stops", "stopped", 0),
        ("expire_share_checks", "share_checks", 0),
        ("run_watch_scans", "watch_scans", 0),
        ("advance_assets", "advanced", 0),
        ("advance_collect_jobs", "collect", 0),
        ("assign_jobs", "assigned", 7),
        ("purge_fs_requests", "fs_requests", 0),
    )
    for step_name, event_name, result in steps:
        def record(connection, *args, name=event_name, step_result=result):
            return _record_step(connection, events, name, step_result)

        monkeypatch.setattr(tick, step_name, record)



def test_asset_retention_runs_after_existing_steps_in_its_own_bounded_step(db_engine, monkeypatch):
    events = []
    cleanup_calls = []
    _patch_existing_steps(monkeypatch, events)

    def cleanup(connection, now, *, limit):
        cleanup_calls.append((now, limit))
        return _record_step(connection, events, "asset_retention", limit)

    monkeypatch.setattr(tick, "cleanup_expired_assets", cleanup)

    result = tick.run_engine_tick(db_engine, _NOW, EngineConfig())

    names = [name for name, _ in events]
    assert names[-3:] == ["assigned", "fs_requests", "asset_retention"]
    assert cleanup_calls == [(_NOW, 100)]
    transactions = dict(events)
    assert transactions["assigned"] != transactions["asset_retention"]
    assert "asset_retention" not in result
    assert result["assigned"] == 7


def test_asset_retention_failure_is_isolated_from_tick_results(db_engine, monkeypatch):
    events = []
    _patch_existing_steps(monkeypatch, events)

    def fail_cleanup(connection, now, *, limit):
        _record_step(connection, events, "asset_retention")
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(tick, "cleanup_expired_assets", fail_cleanup)

    result = tick.run_engine_tick(db_engine, _NOW, EngineConfig())

    assert [name for name, _ in events][-3:] == ["assigned", "fs_requests", "asset_retention"]
    assert result["assigned"] == 7
    assert "asset_retention" not in result
