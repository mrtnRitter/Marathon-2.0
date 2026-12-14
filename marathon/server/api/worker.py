"""Authenticated HTTP endpoints for worker registration and job updates."""

# IMPORTS
import asyncio
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from marathon.server.api.client import client_update_offer
from marathon.server.api.deps import get_engine
from marathon.server.config import EngineConfig
from marathon.server.db.share_checks import complete_share_check
from marathon.server.db.worker_fs_requests import fs_error_kinds, store_fs_result
from marathon.server.db.worker_scan_requests import (
    accept_scan_page,
    record_scan_error,
    record_scan_heartbeat,
)
from marathon.server.engine.jobs import (
    JobNotFound,
    JobWorkerMismatch,
    apply_asset_result,
    apply_job_result,
    start_job,
)
from marathon.server.engine.path_translation import worker_path_context, worker_path_to_unc
from marathon.server.engine.protocol import (
    job_progress,
    poll_commands,
    protocol_version,
    register_worker,
    touch_worker,
)
from marathon.server.worker_auth import check_worker_id, require_worker


# MODELS
class RegisterInput(BaseModel):
    """Worker metadata submitted during registration."""

    worker_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str
    client_version: str
    platform: str = Field(default="", max_length=32)
    capabilities: list[str]
    protocol: int
    available: bool = True
    availability_reason: str = ""


class PollInput(BaseModel):
    """Worker identity and locally running job IDs for long-polling."""

    worker_id: str
    running: list[str] = Field(default_factory=list)
    available: bool = True
    availability_reason: str = ""
    availability_revision: int = -1
    known_status: str | None = None
    known_approved: bool | None = None


class StartInput(BaseModel):
    """Worker identity acknowledging a job assignment."""

    worker_id: str


class ProgressInput(BaseModel):
    """Progress and log updates for an active job."""

    worker_id: str
    progress: int | None = Field(default=None, ge=0, le=100)
    log: list[str] = Field(default_factory=list)
    done: float | None = Field(default=None, ge=0, le=1)
    rate: float | None = Field(default=None, ge=0)
    unit: Literal["MB/s", "fps", "x"] | None = None
    eta_s: float | None = Field(default=None, ge=0)


class SpawnedInput(BaseModel):
    """A child asset emitted by a job result."""

    path: str
    output: str
    log: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] | None = None


class ResultInput(BaseModel):
    """Worker job outcome accepted by the workflow engine."""

    worker_id: str
    outcome: Literal["result", "error", "cancelled"]
    output: str | None = None
    log: list[str] = Field(default_factory=list)
    asset_path: str | None = None
    spawned: list[SpawnedInput] = Field(default_factory=list)
    error: str | None = None
    metadata: dict[str, Any] | None = None
    retry: bool | None = None
    report: dict[str, Any] | None = None
    rate: float | None = None
    rate_unit: Literal["MB/s", "fps", "x"] | None = None


class FsResultInput(BaseModel):
    """Filesystem listing or known worker-side error."""

    result: dict[str, Any] | None = None
    error: str | None = None


# CONFIG
router = APIRouter(prefix="/worker", tags=["worker"])
_empty_poll = {"jobs": [], "cancel": []}


# FUNC
def _set_poll_timeouts(connection) -> None:
    connection.execute(text("SET LOCAL lock_timeout = '2s'"))
    connection.execute(text("SET LOCAL statement_timeout = '2s'"))


def _touch(engine: Engine, worker_id: str, now: datetime, available: bool, reason: str) -> bool:
    with engine.begin() as connection:
        _set_poll_timeouts(connection)
        return touch_worker(connection, worker_id, now, available, reason)


def _poll(
    engine: Engine,
    worker_id: str,
    running: Sequence[str],
    availability_revision: int,
    client_update: Mapping[str, str] | None,
    config: EngineConfig,
) -> dict:
    with engine.begin() as connection:
        _set_poll_timeouts(connection)
        return poll_commands(connection, worker_id, running, availability_revision, client_update, config)


def _consume_background_result(task: asyncio.Task) -> None:
    """Retrieve exceptions from thread work that outlived a disconnected poll."""
    if not task.cancelled():
        task.exception()


async def _run_threadpool_until(deadline: float, stop_requested, function, *args):
    """Run blocking database work while promptly honoring poll shutdown."""
    task = asyncio.create_task(run_in_threadpool(function, *args))
    loop = asyncio.get_running_loop()
    result_retrieved = False
    try:
        while True:
            if await stop_requested():
                return False, None
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False, None
            done, _pending = await asyncio.wait({task}, timeout=min(0.05, remaining))
            if task in done:
                result_retrieved = True
                return True, task.result()
    finally:
        if not result_retrieved:
            task.add_done_callback(_consume_background_result)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/register")
def post_worker_register(
    payload: RegisterInput,
    request: Request,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Register or refresh a worker using the current protocol version."""
    check_worker_id(authenticated_worker_id, payload.worker_id)
    if payload.protocol != protocol_version:
        raise HTTPException(status_code=409, detail="Protokollversion nicht unterstützt")
    config: EngineConfig = request.app.state.engine_config
    ip_address = request.client.host if request.client is not None else None
    with engine.begin() as connection:
        try:
            return register_worker(connection, payload.model_dump(), ip_address, _utc_now(), config)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Worker unbekannt") from exc


@router.post("/poll")
async def post_worker_poll(
    payload: PollInput,
    request: Request,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict:
    """Wait asynchronously for commands while periodically refreshing the worker."""
    check_worker_id(authenticated_worker_id, payload.worker_id)
    config: EngineConfig = request.app.state.engine_config
    client_update = client_update_offer(request)
    shutdown_event = request.app.state.shutdown_event

    async def should_stop() -> bool:
        if shutdown_event.is_set():
            return True
        disconnected = await request.is_disconnected()
        return shutdown_event.is_set() or disconnected

    loop = asyncio.get_running_loop()
    started = loop.time()
    deadline = started + config.poll_timeout_s
    hard_deadline = deadline + 3.0
    last_seen: float | None = None

    while True:
        if await should_stop():
            return _empty_poll
        current = loop.time()
        if last_seen is None or current - last_seen >= 5.0:
            completed, exists = await _run_threadpool_until(
                hard_deadline, should_stop, _touch, engine, payload.worker_id, _utc_now(),
                payload.available, payload.availability_reason[:200]
            )
            if await should_stop():
                return _empty_poll
            if not completed:
                return _empty_poll
            if not exists:
                raise HTTPException(status_code=404, detail="Worker unbekannt")
            last_seen = loop.time()

        if await should_stop():
            return _empty_poll
        completed, response = await _run_threadpool_until(
            hard_deadline, should_stop, _poll, engine, payload.worker_id, payload.running,
            payload.availability_revision, client_update, config
        )
        if await should_stop():
            return _empty_poll
        if not completed:
            return _empty_poll
        status_changed = (
            payload.known_status is not None
            and response.get("status") is not None
            and payload.known_status != response["status"]
        )
        approval_changed = (
            payload.known_approved is not None
            and response.get("approved") is not None
            and payload.known_approved != response["approved"]
        )
        if (
            response["jobs"] or response["cancel"] or "availability" in response
            or "client_update" in response or response.get("fs") or response.get("scan")
            or status_changed or approval_changed
        ):
            return response
        remaining = deadline - loop.time()
        if remaining <= 0:
            return response
        await asyncio.sleep(min(0.5, remaining))
        if await should_stop():
            return _empty_poll


@router.post("/fs-requests/{request_id}/result")
def post_worker_fs_result(
    request_id: str,
    payload: FsResultInput,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, bool]:
    """Store a filesystem request result from its owning worker."""
    fields = payload.model_fields_set
    if fields == {"result"} and isinstance(payload.result, dict):
        result, error = payload.result, None
    elif fields == {"error"} and payload.error in (*fs_error_kinds, "denied"):
        result, error = None, payload.error
    else:
        raise HTTPException(status_code=422, detail="Ungültiges Anfrageergebnis")

    now = _utc_now()
    with engine.begin() as connection:
        accepted = store_fs_result(
            connection, request_id, authenticated_worker_id, now, result, error
        )
        if accepted:
            complete_share_check(connection, request_id, now)
    if not accepted:
        raise HTTPException(status_code=404, detail="Anfrage unbekannt")
    return {"ok": True}


@router.post("/scan-requests/{request_id}/pages")
def post_worker_scan_page(request_id: str, request: Request, payload: Any = Body(...), authenticated_worker_id: str = Depends(require_worker), engine: Engine = Depends(get_engine)) -> dict[str, bool]:
    """Apply one watchfolder scan page from its owning worker."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="Ungültiges Anfrageergebnis")
    if set(payload) == {"error"} and isinstance(payload["error"], str):
        error = payload["error"].strip()
        if not 1 <= len(error) <= 500:
            raise HTTPException(status_code=422, detail="Ungültiges Anfrageergebnis")
        with engine.begin() as connection:
            result = record_scan_error(connection, request_id, authenticated_worker_id, error, _utc_now())
        _raise_scan_status(result)
        return {"ok": True}
    if set(payload) != {"seq", "files", "done"}:
        raise HTTPException(status_code=422, detail="Ungültiges Anfrageergebnis")
    seq, files, done = payload["seq"], payload["files"], payload["done"]
    if (type(seq) is not int or seq < 0 or type(done) is not bool or not isinstance(files, list)
        or len(files) > request.app.state.engine_config.scan_page_files or any(
            not isinstance(item, dict) or set(item) != {"path", "size", "mtime_ns"}
            or not isinstance(item["path"], str) or not 1 <= len(item["path"]) <= 4096
            or type(item["size"]) is not int or item["size"] < 0
            or type(item["mtime_ns"]) is not int or item["mtime_ns"] < 0
            for item in files
        )):
        raise HTTPException(status_code=422, detail="Ungültiges Anfrageergebnis")
    with engine.begin() as connection:
        if files:
            platform, mappings = worker_path_context(connection, authenticated_worker_id)
            files = [
                {**item, "path": worker_path_to_unc(item["path"], platform, mappings)}
                for item in files
            ]
        result = accept_scan_page(connection, request_id, authenticated_worker_id, seq, files, done, _utc_now())
    _raise_scan_status(result)
    return {"ok": True}


@router.post("/scan-requests/{request_id}/heartbeat")
def post_worker_scan_heartbeat(request_id: str, authenticated_worker_id: str = Depends(require_worker), engine: Engine = Depends(get_engine)) -> dict[str, bool]:
    """Record a heartbeat from the worker scanning a watchfolder."""
    with engine.begin() as connection:
        result = record_scan_heartbeat(connection, request_id, authenticated_worker_id, _utc_now())
    _raise_scan_status(result)
    return {"ok": True}


def _raise_scan_status(result: str) -> None:
    if result == "unknown":
        raise HTTPException(status_code=404, detail="Anfrage unbekannt")
    if result == "inactive":
        raise HTTPException(status_code=409, detail="Scan nicht mehr aktiv")
    if result == "gap":
        raise HTTPException(status_code=409, detail="Scan abgebrochen: Seitenfolge unvollständig")


@router.post("/jobs/{job_id}/start")
def post_worker_job_start(
    job_id: str,
    payload: StartInput,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, bool]:
    """Mark an assigned job as started by its worker."""
    check_worker_id(authenticated_worker_id, payload.worker_id)
    try:
        with engine.begin() as connection:
            started = start_job(connection, job_id, payload.worker_id, _utc_now())
    except JobNotFound as exc:
        raise HTTPException(status_code=404, detail="Job nicht gefunden") from exc
    if not started:
        raise HTTPException(status_code=409, detail="Job nicht mehr gültig")
    return {"ok": True}


@router.post("/jobs/{job_id}/progress")
def post_worker_job_progress(
    job_id: str,
    payload: ProgressInput,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, bool]:
    """Persist progress and return whether the worker must cancel the job."""
    check_worker_id(authenticated_worker_id, payload.worker_id)
    try:
        with engine.begin() as connection:
            cancel = job_progress(
                connection,
                job_id,
                payload.worker_id,
                payload.progress,
                payload.log,
                payload.done,
                payload.rate,
                payload.unit,
                payload.eta_s,
            )
    except JobNotFound as exc:
        raise HTTPException(status_code=404, detail="Job nicht gefunden") from exc
    except JobWorkerMismatch as exc:
        raise HTTPException(status_code=403, detail="Job gehört einem anderen Worker") from exc
    return {"cancel": cancel}


@router.post("/jobs/{job_id}/assets/{asset_id}/result")
def post_worker_asset_result(
    job_id: str,
    asset_id: str,
    payload: ResultInput,
    request: Request,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, bool]:
    """Apply one asset result from the assigned worker."""
    check_worker_id(authenticated_worker_id, payload.worker_id)
    try:
        with engine.begin() as connection:
            result = payload.model_dump(exclude={"worker_id"})
            if result["asset_path"] is not None or result["spawned"]:
                platform, mappings = worker_path_context(connection, payload.worker_id)
                result["asset_path"] = worker_path_to_unc(result["asset_path"], platform, mappings)
                for spawned in result["spawned"]:
                    spawned["path"] = worker_path_to_unc(spawned["path"], platform, mappings)
            accepted = apply_asset_result(
                connection,
                job_id,
                asset_id,
                payload.worker_id,
                result,
                _utc_now(),
                request.app.state.engine_config.max_attempts,
            )
    except JobNotFound as exc:
        raise HTTPException(status_code=404, detail="Job nicht gefunden") from exc
    except JobWorkerMismatch as exc:
        raise HTTPException(status_code=403, detail="Job gehört einem anderen Worker") from exc
    return {"accepted": accepted}


@router.post("/jobs/{job_id}/result")
def post_worker_job_result(
    job_id: str,
    payload: ResultInput,
    request: Request,
    authenticated_worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, bool]:
    """Apply a result from the assigned worker and acknowledge acceptance."""
    check_worker_id(authenticated_worker_id, payload.worker_id)
    try:
        with engine.begin() as connection:
            result = payload.model_dump(exclude={"worker_id"})
            if result["asset_path"] is not None or result["spawned"]:
                platform, mappings = worker_path_context(connection, payload.worker_id)
                result["asset_path"] = worker_path_to_unc(result["asset_path"], platform, mappings)
                for spawned in result["spawned"]:
                    spawned["path"] = worker_path_to_unc(spawned["path"], platform, mappings)
            accepted = apply_job_result(
                connection,
                job_id,
                payload.worker_id,
                result,
                _utc_now(),
                request.app.state.engine_config.max_attempts,
            )
    except JobNotFound as exc:
        raise HTTPException(status_code=404, detail="Job nicht gefunden") from exc
    except JobWorkerMismatch as exc:
        raise HTTPException(status_code=403, detail="Job gehört einem anderen Worker") from exc
    return {"accepted": accepted}
