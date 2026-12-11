"""Database operations for worker-specific network path mappings."""

# IMPORTS
from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.common.worker_paths import PathMapping, share_key


# FUNC
class WorkerBusy(Exception):
    """Raised when active work prevents replacing a worker's path mappings."""


def read_path_mappings(connection: Connection, worker_id: str) -> list[PathMapping]:
    """Return a worker's path mappings in configured order."""
    rows = connection.execute(
        text(
            "SELECT share, local FROM worker_path_mappings "
            "WHERE worker_id = :worker_id ORDER BY position"
        ),
        {"worker_id": worker_id},
    ).mappings()
    return [PathMapping(row["share"], row["local"]) for row in rows]


def replace_path_mappings(
    connection: Connection,
    worker_id: str,
    mappings: list[PathMapping],
) -> bool:
    """Replace mappings for an idle worker; return False when it is missing."""
    worker = connection.execute(
        text("SELECT id FROM workers WHERE id = :worker_id FOR UPDATE"),
        {"worker_id": worker_id},
    ).scalar_one_or_none()
    if worker is None:
        return False

    is_busy = connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM jobs WHERE worker_id = :worker_id "
            "AND status IN ('assigned', 'running', 'cancelling')) "
            "OR EXISTS (SELECT 1 FROM worker_scan_requests WHERE worker_id = :worker_id "
            "AND scan_state IN ('pending', 'running'))"
        ),
        {"worker_id": worker_id},
    ).scalar_one()
    if is_busy:
        raise WorkerBusy("Worker arbeitet noch – erst pausieren und laufende Jobs und Scans abwarten")

    connection.execute(
        text("DELETE FROM worker_path_mappings WHERE worker_id = :worker_id"),
        {"worker_id": worker_id},
    )
    if mappings:
        connection.execute(
            text(
                "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
                "VALUES (:worker_id, :share, :share_key, :local, :position)"
            ),
            [
                {
                    "worker_id": worker_id,
                    "share": mapping.share,
                    "share_key": share_key(mapping.share),
                    "local": mapping.local,
                    "position": position,
                }
                for position, mapping in enumerate(mappings)
            ],
        )
    connection.execute(
        text("DELETE FROM worker_share_reachability WHERE worker_id = :worker_id"),
        {"worker_id": worker_id},
    )
    connection.execute(
        text(
            "DELETE FROM worker_fs_requests WHERE worker_id = :worker_id "
            "AND purpose = 'share_check'"
        ),
        {"worker_id": worker_id},
    )
    return True
