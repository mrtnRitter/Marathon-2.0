"""Shared worker-specific network share reachability helpers."""

# IMPORTS
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.common.path_ref import PathRef
from marathon.common.worker_paths import (
    PathMapping,
    auto_mappings,
    share_key,
    share_root,
    to_worker_path,
    uses_mappings,
)
from marathon.modules import module_path_refs
from marathon.server.db.share_checks import (
    open_share_checks,
    reachability,
    request_share_check,
)
from marathon.server.engine.flow import asset_file_path


# FUNC
@dataclass
class ReachContext:
    """Snapshot of workers, their mappings, and current share-check state."""

    platforms: dict[str, str]
    mappings: dict[str, list[PathMapping]]
    results: dict[tuple[str, str], bool]
    open_checks: set[tuple[str, str]]


def load_reach_context(connection: Connection, now: datetime) -> ReachContext:
    """Load the worker and reachability state needed for one engine decision."""
    workers = connection.execute(text("SELECT id, platform FROM workers")).mappings().all()
    mapping_rows = connection.execute(
        text(
            "SELECT worker_id, share, local FROM worker_path_mappings "
            "ORDER BY worker_id, position"
        )
    ).mappings().all()
    platforms = {row["id"]: row["platform"] or "" for row in workers}
    mappings: dict[str, list[PathMapping]] = {}
    for row in mapping_rows:
        mappings.setdefault(row["worker_id"], []).append(PathMapping(row["share"], row["local"]))
    for worker_id, platform in platforms.items():
        automatic = auto_mappings(worker_id, platform)
        if automatic:
            mappings.setdefault(worker_id, []).extend(automatic)
    return ReachContext(
        platforms=platforms,
        mappings=mappings,
        results=reachability(connection, now),
        open_checks=open_share_checks(connection),
    )


def needed_shares(
    type_id: str, settings: Mapping[str, Any], metadata: Mapping[str, Any] | None
) -> list[str]:
    """Return unique network shares required by an asset and its module settings."""
    paths: list[str] = []
    asset_path = asset_file_path(metadata) if metadata is not None else None
    if asset_path:
        paths.append(asset_path)
    paths.extend(
        ref.path
        for _, ref in module_path_refs(type_id, settings)
        if isinstance(ref, PathRef) and ref.location == "network"
    )

    shares: list[str] = []
    seen: set[str] = set()
    for path in paths:
        share = share_root(path)
        if share is None:
            continue
        key = share_key(share)
        if key not in seen:
            seen.add(key)
            shares.append(share)
    return shares


def worker_reach(
    context: ReachContext, worker_id: str, shares: Sequence[str]
) -> tuple[str, str | None]:
    """Return whether a worker reaches all shares, and the first blocking share."""
    if not shares:
        return "reachable", None

    platform = context.platforms.get(worker_id, "")
    mappings = context.mappings.get(worker_id, [])
    for share in shares:
        key = share_key(share)
        if uses_mappings(platform) and to_worker_path(share, platform, mappings) is None:
            return "unreachable", share
        if context.results.get((worker_id, key)) is False:
            return "unreachable", share

    for share in shares:
        if context.results.get((worker_id, share_key(share))) is not True:
            return "pending", share
    return "reachable", None


def request_missing_checks(
    connection: Connection,
    context: ReachContext,
    worker_id: str,
    shares: Sequence[str],
    now: datetime,
) -> None:
    """Request checks for shares without a result, open check, or translatable path."""
    platform = context.platforms.get(worker_id, "")
    mappings = context.mappings.get(worker_id, [])
    for share in shares:
        key = share_key(share)
        pair = (worker_id, key)
        if pair in context.results or pair in context.open_checks:
            continue
        worker_path = to_worker_path(share, platform, mappings)
        if worker_path is None:
            continue
        request_share_check(connection, worker_id, key, worker_path, now)
        context.open_checks.add(pair)


def unreached_share(
    context: ReachContext, worker_ids: Sequence[str], shares: Sequence[str]
) -> str:
    """Return the first share no worker reaches, or all shares joined by comma-space."""
    for share in shares:
        if not any(worker_reach(context, worker_id, [share])[0] == "reachable" for worker_id in worker_ids):
            return share
    return ", ".join(shares)
