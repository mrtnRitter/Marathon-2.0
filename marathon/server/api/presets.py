"""Authenticated endpoints for listing and creating presets."""

# IMPORTS
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.preset_writes import PresetValidationError, create_preset, list_presets


# MODELS
class PresetInput(BaseModel):
    """Metadata supplied when creating a preset."""

    name: str
    description: str = ""


# ROUTES
router = APIRouter(tags=["presets"])


@router.get("/presets")
def get_presets(
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, list[dict[str, Any]]]:
    """Return all presets visible to the signed-in user."""
    with engine.begin() as connection:
        return {"presets": list_presets(connection, user)}


@router.post("/presets", status_code=status.HTTP_201_CREATED)
def post_preset(
    payload: PresetInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Create a private preset and return its list entry."""
    try:
        with engine.begin() as connection:
            return create_preset(connection, user, payload.name, payload.description)
    except PresetValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
