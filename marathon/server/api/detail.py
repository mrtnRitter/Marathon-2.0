"""Workflow graph, module activity, and asset detail endpoints."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.engine import Engine

from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.object_access import require_access
from marathon.server.db.detail_queries import (
    get_asset_detail, get_graph, get_module_activity, get_workflow_progress,
)


router = APIRouter(tags=["detail"])


@router.get("/workflows/{workflow_id}/graph")
def get_workflow_graph(
    workflow_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Return the current workflow graph or a not-found response."""
    with engine.connect() as connection:
        require_access(connection, user, "workflow", workflow_id, "view")
        graph = get_graph(connection, workflow_id, user)
    if graph is None:
        raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
    return graph


@router.get("/workflows/{workflow_id}/modules/{module_id}/activity")
def get_workflow_module_activity(
    workflow_id: str,
    module_id: str,
    window: Literal["start", "day", "hour", "minute"] = Query(default="start"),
    jobs_window: Literal["start", "day", "hour", "minute"] | None = Query(default=None),
    assets_window: Literal["start", "day", "hour", "minute"] | None = Query(default=None),
    workers_window: Literal["start", "day", "hour", "minute"] | None = Query(default=None),
    logs_window: Literal["start", "day", "hour", "minute"] | None = Query(default=None),
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Return activity for a current workflow module or a not-found response."""
    with engine.connect() as connection:
        require_access(connection, user, "workflow", workflow_id, "view")
        activity = get_module_activity(
            connection, workflow_id, module_id, user, window,
            windows={
                "jobs": jobs_window or window,
                "assets": assets_window or window,
                "workers": workers_window or window,
                "logs": logs_window or window,
            },
        )
    if activity is None:
        raise HTTPException(status_code=404, detail="Modul nicht gefunden")
    return activity


@router.get("/workflows/{workflow_id}/progress")
def get_workflow_progress_view(
    workflow_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Return current progress for modules with active work."""
    with engine.connect() as connection:
        require_access(connection, user, "workflow", workflow_id, "view")
        progress = get_workflow_progress(connection, workflow_id)
    if progress is None:
        raise HTTPException(status_code=404, detail="Workflow nicht gefunden")
    return progress


@router.get("/assets/{asset_id}")
def get_asset(
    asset_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Return one asset with its history and job timeline."""
    with engine.connect() as connection:
        detail = get_asset_detail(connection, asset_id, user=user)
    if detail is None:
        raise HTTPException(status_code=404, detail="Asset nicht gefunden")
    return detail
