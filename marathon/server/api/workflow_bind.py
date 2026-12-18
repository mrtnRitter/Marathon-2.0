"""Bind local workflow paths to a worker and test their availability."""

# IMPORTS
import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from marathon.common.path_ref import PathRef, path_ref_dict
from marathon.modules import module_path_refs, set_setting_path, setting_path_label
from marathon.server.api import local_fs
from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.detail_queries import get_graph
from marathon.server.db.edit_locks import LockHeld, active_foreign_lock
from marathon.server.db.object_access import log_intervention, require_access
from marathon.server.db.queries import get_worker
from marathon.server.db.workflow_writes import (
    WorkflowConflict,
    WorkflowValidationError,
    save_graph,
)
from marathon.server.local_worker import request_local_worker


# CONFIG
router = APIRouter(tags=["workflows"])
path_test_timeout_s = 10.0
_timeout_message = "Dieser Rechner antwortet nicht – läuft der Marathon-Client?"
_busy_workflow_message = "Workflow erst stoppen und laufende Jobs abwarten"


# MODELS
class BindLocalWorkerInput(BaseModel):
    """Worker selected for local workflow paths."""

    worker_id: str


# FUNC
def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _workflow_is_busy(connection: Connection, workflow_id: str, *, lock: bool = False) -> bool:
    """Return whether the workflow or one of its jobs is still active."""
    lock_clause = " FOR UPDATE" if lock else ""
    workflow = connection.execute(
        text(
            "SELECT active, pausing, paused FROM workflows "
            "WHERE id = :id AND deleted_at IS NULL" + lock_clause
        ),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
    if workflow["active"] or workflow["pausing"] or workflow["paused"]:
        return True
    return bool(connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM jobs WHERE workflow_id = :id "
            "AND status IN ('assigned', 'running', 'cancelling'))"
        ),
        {"id": workflow_id},
    ).scalar_one())


def _path_refs(modules: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str, PathRef]]:
    """Return parseable module-local path references in graph order."""
    return [
        (module, key, ref)
        for module in modules
        for key, ref in module_path_refs(module["type_id"], module["settings"])
        if ref.location == "local"
    ]


def _path_check_result(kind: str, value: Any, path: str) -> tuple[str, str | None]:
    """Convert a worker listing outcome to the binding check contract."""
    if kind == "result":
        return "ok", None
    if kind == "error" and value == "not_found":
        return "missing", f"Ordner nicht gefunden: {path}"
    if kind == "error" and value == "no_access":
        return "error", f"Kein Zugriff auf {path}"
    if kind == "error" and value == "unreadable":
        return "error", f"Ordner nicht lesbar: {path}"
    return "error", _timeout_message


# MAIN
@router.post("/workflows/{workflow_id}/bind-local-worker")
async def post_bind_local_worker(
    workflow_id: str,
    payload: BindLocalWorkerInput,
    request: Request,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Save a worker selection for every local path and test those folders."""
    worker_id = payload.worker_id
    try:
        with engine.begin() as connection:
            require_access(connection, user, "workflow", workflow_id, "edit")
            if worker_id == "server-worker":
                raise HTTPException(status_code=403, detail="Kein Zugriff auf diesen Rechner")
            worker = get_worker(connection, worker_id)
            if worker is None:
                raise HTTPException(status_code=404, detail="Rechner nicht gefunden")
            if not user.is_admin and request_local_worker(request, connection, _utc_now()) != worker_id:
                raise HTTPException(status_code=403, detail="Kein Zugriff auf diesen Rechner")
            if not worker["approved"]:
                raise HTTPException(
                    status_code=403,
                    detail="Dieser Worker wartet auf Freigabe durch einen Administrator",
                )
            if _workflow_is_busy(connection, workflow_id):
                raise HTTPException(status_code=409, detail=_busy_workflow_message)

            foreign_lock = active_foreign_lock(connection, "workflow", workflow_id)
            if foreign_lock is not None and foreign_lock["user_id"] != user.id:
                raise HTTPException(
                    status_code=409,
                    detail=str(LockHeld(foreign_lock["name"])),
                )

            graph = get_graph(connection, workflow_id, user=user)
            if graph is None:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            modules = graph["modules"]
            refs = _path_refs(modules)
            if not refs:
                raise HTTPException(status_code=422, detail="Workflow hat keine lokalen Pfade")

            for module, key, ref in refs:
                value = path_ref_dict(PathRef(ref.location, worker_id, ref.path))
                module["settings"] = set_setting_path(module["settings"], key, value)

            locked_workflow = connection.execute(
                text(
                    "SELECT current_version FROM workflows "
                    "WHERE id = :id AND deleted_at IS NULL FOR UPDATE"
                ),
                {"id": workflow_id},
            ).mappings().one_or_none()
            if locked_workflow is None:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            if _workflow_is_busy(connection, workflow_id, lock=True):
                raise HTTPException(status_code=409, detail=_busy_workflow_message)

            version = save_graph(
                connection,
                workflow_id,
                locked_workflow["current_version"],
                modules,
                graph["connections"],
                user=user,
            )
            if version is None:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            log_intervention(
                connection,
                user,
                "workflow",
                workflow_id,
                f"Auf Rechner {worker['name']} umgestellt",
            )
            saved_graph = get_graph(connection, workflow_id, user=user)
            if saved_graph is None:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
    except WorkflowConflict as exc:
        raise HTTPException(
            status_code=409,
            detail="Workflow wurde zwischenzeitlich geändert. Bitte neu laden.",
        ) from exc
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    loop = asyncio.get_running_loop()
    deadline = loop.time() + path_test_timeout_s
    outcomes: dict[str, tuple[str, str | None, str]] = {}
    timed_out = False
    for _module, _key, ref in refs:
        raw_path = ref.path
        try:
            normalized_path = local_fs._normalize_path(raw_path)
        except HTTPException as exc:
            identity = raw_path.replace("/", "\\").rstrip("\\").casefold()
            outcomes.setdefault(identity, ("error", str(exc.detail), raw_path))
            continue
        identity = normalized_path.casefold()
        if identity in outcomes:
            continue

        if timed_out or loop.time() >= deadline:
            outcomes[identity] = ("error", _timeout_message, normalized_path)
            timed_out = True
            continue
        kind, value = await local_fs.await_worker_listing(
            request, engine, worker_id, normalized_path, False, deadline
        )
        if kind == "timeout" or loop.time() >= deadline:
            timed_out = True
            outcomes[identity] = ("error", _timeout_message, normalized_path)
            continue
        status, message = _path_check_result(kind, value, normalized_path)
        outcomes[identity] = (status, message, normalized_path)

    checks = []
    for module, key, ref in refs:
        try:
            identity = local_fs._normalize_path(ref.path).casefold()
        except HTTPException:
            identity = ref.path.replace("/", "\\").rstrip("\\").casefold()
        status, message, normalized_path = outcomes[identity]
        if status == "missing" and "]." in key:
            message = f"{setting_path_label(module['type_id'], key)} – {message}"
        checks.append({
            "module_id": module["id"],
            "key": key,
            "path": normalized_path,
            "status": status,
            "message": message,
        })
    return {"graph": saved_graph, "checks": checks}
