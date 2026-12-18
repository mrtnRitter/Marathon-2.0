"""Authenticated filesystem listings from a browser's local worker."""

# IMPORTS
import asyncio
from collections.abc import Awaitable, Callable
import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from marathon.server.api.deps import current_user, get_engine
from marathon.server.api.worker import _run_threadpool_until
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.queries import get_worker
from marathon.server.db.worker_fs_requests import (
    create_fs_request,
    delete_fs_request,
    fs_request_timeout_s,
    read_fs_request,
)
from marathon.server.local_worker import request_local_worker


# CONFIG
router = APIRouter(prefix="/local-worker", tags=["local-worker"])
logger = logging.getLogger(__name__)
_path_error = "Nur Laufwerke dieses Rechners, z. B. D:\\Ingest"
_timeout_error = "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"
_drive_path = re.compile(r"^[A-Za-z]:\\")


# FUNC
def _normalize_path(path: str) -> str:
    """Normalize an absolute local drive path or raise the documented 422 error."""
    normalized = path.replace("/", "\\")
    if normalized:
        if normalized.endswith("\\") and not re.fullmatch(r"[A-Za-z]:\\", normalized):
            normalized = normalized.rstrip("\\")
        if not _drive_path.match(normalized):
            raise HTTPException(status_code=422, detail=_path_error)
        if not re.fullmatch(r"[A-Za-z]:\\", normalized):
            segments = normalized[3:].split("\\")
            if any(not segment.rstrip(" .") or segment.rstrip(" .") in {".", ".."} for segment in segments):
                raise HTTPException(status_code=422, detail=_path_error)
    return normalized


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _create_request(engine: Engine, worker_id: str, path: str, include_files: bool) -> str:
    """Create the worker request in its own transaction."""
    with engine.begin() as connection:
        return create_fs_request(connection, worker_id, path, include_files, _utc_now())


def _read_request(engine: Engine, request_id: str) -> dict | None:
    """Read one worker request in a short transaction."""
    with engine.begin() as connection:
        return read_fs_request(connection, request_id)


def _delete_request(engine: Engine, request_id: str) -> None:
    """Delete one worker request in a short transaction."""
    with engine.begin() as connection:
        delete_fs_request(connection, request_id)


def _log_delete_failure(future: asyncio.Future, request_id: str) -> None:
    """Retrieve a background deletion error so it cannot go unhandled."""
    if future.cancelled():
        return
    try:
        future.result()
    except Exception:
        logger.exception("Could not delete local filesystem request %s", request_id)


def _schedule_deletion(engine: Engine, request_id: str) -> None:
    loop = asyncio.get_running_loop()
    deletion = loop.run_in_executor(None, _delete_request, engine, request_id)
    deletion.add_done_callback(lambda future: _log_delete_failure(future, request_id))


def _discard_late_request(creation: asyncio.Task[str], engine: Engine) -> None:
    if creation.cancelled():
        return
    try:
        request_id = creation.result()
    except Exception:
        logger.exception("Late local filesystem request creation failed")
        return
    _schedule_deletion(engine, request_id)


async def _create_request_until(
    engine: Engine,
    worker_id: str,
    path: str,
    include_files: bool,
    deadline: float,
    should_stop: Callable[[], Awaitable[bool]],
) -> str | None:
    loop = asyncio.get_running_loop()
    if await should_stop() or loop.time() >= deadline:
        return None

    creation = asyncio.create_task(run_in_threadpool(_create_request, engine, worker_id, path, include_files))
    accepted = False
    try:
        while (remaining := deadline - loop.time()) > 0:
            done, _ = await asyncio.wait({creation}, timeout=min(0.05, remaining))
            if await should_stop() or loop.time() >= deadline:
                return None
            if done:
                accepted = True
                return creation.result()
        return None
    finally:
        if not accepted:
            # A running thread may still commit after the caller has stopped waiting.
            creation.add_done_callback(lambda task: _discard_late_request(task, engine))


def _raise_worker_error(error: str, path: str) -> None:
    """Translate a worker filesystem error to the public API response."""
    if error == "not_found":
        raise HTTPException(status_code=404, detail=f"Ordner nicht gefunden: {path}")
    if error == "no_access":
        raise HTTPException(status_code=403, detail=f"Kein Zugriff auf {path}")
    if error == "unreadable":
        detail = "Laufwerke nicht lesbar" if not path else f"Ordner nicht lesbar: {path}"
        raise HTTPException(status_code=502, detail=detail)
    raise HTTPException(status_code=504, detail=_timeout_error)


async def await_worker_listing(
    request: Request,
    engine: Engine,
    worker_id: str,
    path: str,
    include_files: bool,
    deadline: float,
) -> tuple[str, Any]:
    """Wait for one listing until its shared event-loop deadline."""
    loop = asyncio.get_running_loop()
    shutdown_event = request.app.state.shutdown_event

    async def should_stop() -> bool:
        if shutdown_event.is_set():
            return True
        disconnected = await request.is_disconnected()
        return shutdown_event.is_set() or disconnected

    request_id = await _create_request_until(engine, worker_id, path, include_files, deadline, should_stop)
    if request_id is None:
        return "timeout", None

    try:
        while not await should_stop() and loop.time() < deadline:
            completed, record = await _run_threadpool_until(
                deadline, should_stop, _read_request, engine, request_id
            )
            if not completed or record is None or await should_stop() or loop.time() >= deadline:
                return "timeout", None
            if record["result"] is not None:
                return "result", record["result"]
            if record["error"] is not None:
                return "error", record["error"]

            remaining = deadline - loop.time()
            if remaining <= 0:
                return "timeout", None
            await asyncio.sleep(min(0.2, remaining))
        return "timeout", None
    finally:
        _schedule_deletion(engine, request_id)

# MAIN
@router.get("/entries")
async def get_local_worker_entries(
    request: Request,
    worker_id: str = Query(...),
    path: str = Query(""),
    include_files: bool = Query(True),
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict:
    """List directories on a worker authorized by presence proof or admin role."""
    if worker_id == "server-worker":
        raise HTTPException(status_code=403, detail="Kein Zugriff auf diesen Rechner")
    normalized_path = _normalize_path(path)

    now = _utc_now()
    with engine.begin() as connection:
        worker = get_worker(connection, worker_id)
        if worker is None:
            raise HTTPException(status_code=404, detail="Rechner nicht gefunden")
        if not user.is_admin and request_local_worker(request, connection, now) != worker_id:
            raise HTTPException(status_code=403, detail="Kein Zugriff auf diesen Rechner")
        if not worker["approved"]:
            raise HTTPException(
                status_code=403,
                detail="Dieser Worker wartet auf Freigabe durch einen Administrator",
            )

    loop = asyncio.get_running_loop()
    deadline = loop.time() + fs_request_timeout_s
    kind, value = await await_worker_listing(
        request, engine, worker_id, normalized_path, include_files, deadline
    )
    if kind == "result":
        return {**value, "worker_id": worker_id}
    if kind == "error":
        _raise_worker_error(value, normalized_path)
    raise HTTPException(status_code=504, detail=_timeout_error)



# EXEC
