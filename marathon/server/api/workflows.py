"""Workflow write endpoints."""

# IMPORTS
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field, StrictBool, StrictInt, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Engine

from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.detail_queries import get_graph
from marathon.server.engine.jobs import graph_impact, stop_workflow
from marathon.server.db.edit_locks import LockMissing, lock_missing_text, require_lock
from marathon.server.db.object_access import log_intervention, require_access
from marathon.server.db.queries import get_workflow
from marathon.server.db.trash_writes import trash_workflow
from marathon.server.db.workflow_checks import module_notices
from marathon.server.db.workflow_reach import WorkflowReachError, current_modules, require_usable_entries, workflow_entry_ids
from marathon.server.db.workflow_writes import (
    resolve_graph,
    WorkflowConflict,
    WorkflowNotStartable,
    WorkflowRetentionShorteningError,
    WorkflowValidationError,
    create_workflow,
    duplicate_workflow,
    set_workflow_active,
    save_graph,
    update_workflow,
)


# MODELS
class ScheduleInput(BaseModel):
    """Schedule interval and first scheduled timestamp."""

    every: int
    unit: str
    start: datetime


class AssetRetentionInput(BaseModel):
    """Asset-retention mode and its optional day count."""

    mode: Literal["default", "days", "unlimited"]
    days: StrictInt | None = None

    @model_validator(mode="after")
    def validate_days(self) -> "AssetRetentionInput":
        """Require bounded positive whole days only in custom mode."""
        if self.mode == "days":
            if self.days is None or not 1 <= self.days <= 36500:
                raise ValueError("Tage müssen zwischen 1 und 36500 liegen")
        elif self.days is not None:
            raise ValueError("Tage sind nur für die benutzerdefinierte Frist zulässig")
        return self


class WorkflowInput(BaseModel):
    """Metadata supplied when creating or updating a workflow."""

    name: str
    description: str = ""
    schedule: ScheduleInput | None = None
    asset_retention: AssetRetentionInput | None = None
    confirm_asset_retention_shortening: StrictBool = False

    @model_validator(mode="after")
    def reject_null_asset_retention(self) -> "WorkflowInput":
        """Treat omission as unchanged but reject an explicit null setting."""
        if "asset_retention" in self.model_fields_set and self.asset_retention is None:
            raise ValueError("Asset-Aufbewahrung muss ein Objekt sein")
        return self


class ActiveInput(BaseModel):
    """Strict boolean payload for changing a workflow active state."""

    active: StrictBool


class PositionInput(BaseModel):
    """Two-dimensional editor position for a workflow module."""

    x: float
    y: float


class ModuleInput(BaseModel):
    """Editable module data stored in a workflow graph version."""

    id: str
    type_id: str
    name: str
    description: str = ""
    position: PositionInput
    settings: dict[str, Any] = Field(default_factory=dict)
    locked: bool = False


class ConnectionInput(BaseModel):
    """Directed edge from a module output to a target module."""

    source_module_id: str
    source_output_id: str
    target_module_id: str


class GraphInput(BaseModel):
    """Graph payload based on the version currently shown in the editor."""

    base_version: int
    modules: list[ModuleInput]
    connections: list[ConnectionInput]


class ModuleNoticeInput(BaseModel):
    """Module data used to check preset and profile revision notices."""

    id: str = Field(min_length=1)
    type_id: str
    settings: dict[str, Any]


class ModuleNoticesInput(BaseModel):
    """Bounded set of modules supplied for notice evaluation."""

    modules: list[ModuleNoticeInput] = Field(min_length=1, max_length=500)


# ROUTES
router = APIRouter(tags=["workflows"])


@router.post("/workflows", status_code=status.HTTP_201_CREATED)
def post_workflow(
    payload: WorkflowInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Create a workflow and return its initial metadata in the same transaction."""
    try:
        with engine.begin() as connection:
            workflow_id = create_workflow(
                connection,
                payload.name,
                payload.description,
                payload.schedule.model_dump() if payload.schedule else None,
                datetime.now(timezone.utc),
                owner_user_id=None if user.is_admin else user.id,
                asset_retention=payload.asset_retention.model_dump() if payload.asset_retention else None,
            )
            workflow = get_workflow(connection, workflow_id, user)
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return workflow


@router.post("/workflows/{workflow_id}/duplicate", status_code=status.HTTP_201_CREATED)
def post_duplicate_workflow(
    workflow_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Duplicate a workflow and return its metadata in the same transaction."""
    try:
        with engine.begin() as connection:
            require_access(connection, user, "workflow", workflow_id, "edit")
            if not user.is_admin:
                require_usable_entries(connection, [user.id], workflow_entry_ids(current_modules(connection, workflow_id)))
            duplicate_id = duplicate_workflow(
                connection,
                workflow_id,
                datetime.now(timezone.utc),
                owner_user_id=None if user.is_admin else user.id,
            )
            if duplicate_id is None:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            workflow = get_workflow(connection, duplicate_id, user)
    except (WorkflowValidationError, WorkflowReachError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return workflow


@router.put("/workflows/{workflow_id}")
def put_workflow(
    workflow_id: str,
    payload: WorkflowInput,
    edit_lock: str | None = Header(default=None, alias="X-Edit-Lock"),
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Update workflow metadata and return it within the write transaction."""
    try:
        with engine.begin() as connection:
            require_access(connection, user, "workflow", workflow_id, "edit")
            try:
                require_lock(connection, "workflow", workflow_id, edit_lock)
            except LockMissing as exc:
                raise HTTPException(status_code=409, detail=lock_missing_text) from exc
            updated = update_workflow(
                connection,
                workflow_id,
                payload.name,
                payload.description,
                payload.schedule.model_dump() if payload.schedule else None,
                datetime.now(timezone.utc),
                asset_retention=payload.asset_retention.model_dump() if payload.asset_retention else None,
                confirm_asset_retention_shortening=payload.confirm_asset_retention_shortening,
            )
            if not updated:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            log_intervention(connection, user, "workflow", workflow_id, "Bearbeitet")
            workflow = get_workflow(connection, workflow_id, user)
    except WorkflowRetentionShorteningError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return workflow


@router.put("/workflows/{workflow_id}/active")
def put_workflow_active(
    workflow_id: str,
    payload: ActiveInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Set a workflow's active state and return its metadata."""
    try:
        with engine.begin() as connection:
            require_access(connection, user, "workflow", workflow_id, "use")
            updated = set_workflow_active(connection, workflow_id, payload.active)
            if not updated:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            workflow = get_workflow(connection, workflow_id, user)
    except WorkflowNotStartable as exc:
        raise HTTPException(
            status_code=409,
            detail="Workflow kann nicht gestartet werden. " + str(exc),
        ) from exc
    return workflow


@router.post("/workflows/{workflow_id}/stop")
def post_workflow_stop(
    workflow_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Stop a workflow immediately and return its updated metadata."""
    now = datetime.now(timezone.utc)
    with engine.begin() as connection:
        require_access(connection, user, "workflow", workflow_id, "use")
        if not stop_workflow(connection, workflow_id, now):
            raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
        workflow = get_workflow(connection, workflow_id, user)
    return workflow


@router.delete("/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow_by_id(
    workflow_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Move an owned workflow into trash and return an empty 204 response."""
    now = datetime.now(timezone.utc)
    with engine.begin() as connection:
        require_access(connection, user, "workflow", workflow_id, "owner")
        log_intervention(connection, user, "workflow", workflow_id, "Gelöscht")
        deleted = trash_workflow(connection, workflow_id, now)
        if not deleted:
            raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/workflows/{workflow_id}/graph")
def put_workflow_graph(
    workflow_id: str,
    payload: GraphInput,
    edit_lock: str | None = Header(default=None, alias="X-Edit-Lock"),
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Save a new graph version and return it from the same transaction."""
    try:
        with engine.begin() as connection:
            require_access(connection, user, "workflow", workflow_id, "edit")
            try:
                require_lock(connection, "workflow", workflow_id, edit_lock)
            except LockMissing as exc:
                raise HTTPException(status_code=409, detail=lock_missing_text) from exc
            new_version = save_graph(
                connection,
                workflow_id,
                payload.base_version,
                [module.model_dump() for module in payload.modules],
                [item.model_dump() for item in payload.connections],
                user=user,
            )
            if new_version is None:
                raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
            log_intervention(connection, user, "workflow", workflow_id, "Bearbeitet")
            graph = get_graph(connection, workflow_id, user=user)
    except WorkflowConflict as exc:
        raise HTTPException(
            status_code=409,
            detail="Workflow wurde zwischenzeitlich geändert. Bitte neu laden.",
        ) from exc
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return graph


@router.post("/workflows/{workflow_id}/graph/impact")
def post_workflow_graph_impact(
    workflow_id: str,
    payload: GraphInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Return impact for modules removed from the proposed graph."""
    with engine.begin() as connection:
        require_access(connection, user, "workflow", workflow_id, "edit")
        exists = connection.execute(
            text("SELECT id FROM workflows WHERE id = :id FOR SHARE"), {"id": workflow_id}
        ).scalar_one_or_none()
        if exists is None:
            raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
        try:
            modules, connections = resolve_graph(
                connection,
                [module.model_dump() for module in payload.modules],
                [item.model_dump() for item in payload.connections],
            )
        except WorkflowValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        impact = graph_impact(
            connection,
            workflow_id,
            [module["id"] for module in modules],
            [
                (item["source_module_id"], item["source_output_id"], item["target_module_id"])
                for item in connections
            ],
        )
        return impact


@router.post("/workflows/{workflow_id}/notices")
def post_workflow_notices(
    workflow_id: str,
    payload: ModuleNoticesInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Return revision notices for the supplied editor modules without writing."""
    seen_ids: set[str] = set()
    for module in payload.modules:
        if module.id in seen_ids:
            raise HTTPException(status_code=422, detail=f"Modul-ID doppelt: {module.id}")
        seen_ids.add(module.id)

    with engine.connect() as connection:
        require_access(connection, user, "workflow", workflow_id, "view")
        modules = [module.model_dump() for module in payload.modules]
        return {"modules": module_notices(connection, modules, user)}
