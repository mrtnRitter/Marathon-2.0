"""Translate network paths at the worker protocol boundary."""

# IMPORTS
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.common.worker_paths import (
    PathMapping,
    auto_mappings,
    from_worker_path,
    to_worker_path,
    uses_mappings,
)
from marathon.modules import module_path_refs, set_setting_path
from marathon.server.db.worker_path_mappings import read_path_mappings


# FUNC
def worker_path_context(connection: Connection, worker_id: str) -> tuple[str, list[PathMapping]]:
    """Return a worker's platform and effective network path mappings."""
    platform = connection.execute(
        text("SELECT platform FROM workers WHERE id = :worker_id"),
        {"worker_id": worker_id},
    ).scalar_one_or_none()
    if platform is None:
        return "", []
    return platform, read_path_mappings(connection, worker_id) + auto_mappings(worker_id, platform)


def job_for_worker(
    job: Mapping[str, Any],
    platform: str,
    mappings: Sequence[PathMapping],
) -> dict[str, Any]:
    """Return an independent poll-job copy with network paths translated."""
    translated = deepcopy(dict(job))
    if not uses_mappings(platform):
        return translated

    settings = translated.get("settings")
    if isinstance(settings, dict):
        for key, ref in module_path_refs(translated.get("type_id", ""), settings):
            if ref.location != "network":
                continue
            worker_path = to_worker_path(ref.path, platform, mappings)
            if worker_path is not None:
                settings = set_setting_path(settings, key, worker_path)
        translated["settings"] = settings

    assets = translated.get("assets")
    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            path = asset.get("path")
            if isinstance(path, str):
                worker_path = to_worker_path(path, platform, mappings)
                if worker_path is not None:
                    asset["path"] = worker_path
            metadata = asset.get("metadata")
            if not isinstance(metadata, dict):
                continue
            for key in ("path", "source_path"):
                path = metadata.get(key)
                if not isinstance(path, str):
                    continue
                worker_path = to_worker_path(path, platform, mappings)
                if worker_path is not None:
                    metadata[key] = worker_path
    return translated


def worker_path_to_unc(
    path: str | None,
    platform: str,
    mappings: Sequence[PathMapping],
) -> str | None:
    """Translate a worker-side mapped path back to UNC, preserving ``None``."""
    if path is None:
        return None
    return from_worker_path(path, platform, mappings)
