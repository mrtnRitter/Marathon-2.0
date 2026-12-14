"""Administrator endpoints for listing, restoring, and deleting trashed objects."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.engine import Engine

from marathon.server.api.deps import get_engine, require_admin
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.profile_writes import ProfileConflict, ProfileForbidden
from marathon.server.db.trash_writes import (
    list_trash,
    purge_trash_item,
    restore_preset,
    restore_profile,
    restore_workflow,
)


router = APIRouter(tags=["trash"])


@router.get("/trash")
def get_trash(
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> list[dict[str, Any]]:
    """Return objects still inside their trash retention period."""
    now = datetime.now(timezone.utc)
    with engine.begin() as connection:
        return list_trash(connection, now)


@router.post("/trash/{object_type}/{object_id}/restore")
def post_restore_trash(
    object_type: str,
    object_id: str,
    admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Restore a workflow or preset while it remains in trash."""
    now = datetime.now(timezone.utc)
    with engine.begin() as connection:
        if object_type == "workflow":
            restored = restore_workflow(connection, object_id, admin, now)
        elif object_type == "preset":
            restored = restore_preset(connection, object_id, admin, now)
        elif object_type == "profile":
            try:
                restored = restore_profile(connection, object_id, admin, now)
            except ProfileConflict as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            except ProfileForbidden as error:
                raise HTTPException(status_code=403, detail=str(error)) from error
        else:
            restored = None
    if restored is None:
        raise HTTPException(status_code=404, detail="Nicht mehr im Papierkorb")
    return restored


@router.delete("/trash/{object_type}/{object_id}")
def delete_trash_item(
    object_type: str,
    object_id: str,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Permanently delete a workflow or preset from trash."""
    with engine.begin() as connection:
        deleted = purge_trash_item(connection, object_type, object_id)
    if deleted is None:
        raise HTTPException(status_code=404, detail="Nicht mehr im Papierkorb")
    return deleted
