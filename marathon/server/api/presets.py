"""Authenticated endpoints for listing, editing, and reading presets."""

# IMPORTS
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.preset_writes import (
    PresetConflict,
    PresetForbidden,
    PresetNotFound,
    PresetValidationError,
    create_preset,
    delete_preset,
    get_preset_revision,
    list_presets,
    update_preset,
)


# MODELS
class PresetInput(BaseModel):
    """Metadata and module values supplied when creating a preset."""

    name: str
    description: str = ""
    module_type_id: str | None = None
    base_preset_id: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    locked_keys: list[str] = Field(default_factory=list)
    hidden_keys: list[str] = Field(default_factory=list)


class PresetUpdate(BaseModel):
    """Metadata and module values supplied when updating a preset."""

    name: str
    description: str = ""
    settings: dict[str, Any]
    locked_keys: list[str]
    hidden_keys: list[str]
    module_type_id: str | None = None


# ROUTES
router = APIRouter(tags=["presets"])


def _raise_preset_http_error(error: Exception) -> None:
    """Translate preset domain errors into their documented HTTP responses."""
    if isinstance(error, PresetNotFound):
        raise HTTPException(status_code=404, detail=str(error)) from error
    if isinstance(error, PresetForbidden):
        raise HTTPException(status_code=403, detail=str(error)) from error
    if isinstance(error, PresetValidationError):
        raise HTTPException(status_code=422, detail=str(error)) from error
    if isinstance(error, PresetConflict):
        raise HTTPException(status_code=409, detail=error.detail) from error
    if isinstance(error, OperationalError) and getattr(error.orig, "sqlstate", None) in {"55P03", "40P01"}:
        raise HTTPException(status_code=409, detail="Das Preset wird gerade geändert. Versuche es erneut.") from error
    raise error


@router.get("/presets")
def get_presets(
    module_type_id: str | None = None,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, list[dict[str, Any]]]:
    """Return the presets visible to the signed-in user."""
    with engine.begin() as connection:
        return {"presets": list_presets(connection, user, module_type_id)}


@router.post("/presets", status_code=status.HTTP_201_CREATED)
def post_preset(
    payload: PresetInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Create a preset and its first revision."""
    try:
        with engine.begin() as connection:
            return create_preset(
                connection, user, payload.name, payload.description, payload.module_type_id,
                payload.settings, payload.locked_keys, payload.hidden_keys, base_preset_id=payload.base_preset_id,
            )
    except (PresetValidationError, PresetForbidden, PresetConflict, PresetNotFound, OperationalError) as exc:
        _raise_preset_http_error(exc)


@router.put("/presets/{preset_id}")
def put_preset(
    preset_id: str,
    payload: PresetUpdate,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Update a preset and append its next revision."""
    try:
        with engine.begin() as connection:
            return update_preset(
                connection, user, preset_id, payload.name, payload.description,
                payload.settings, payload.locked_keys, payload.hidden_keys, payload.module_type_id,
            )
    except (PresetValidationError, PresetForbidden, PresetConflict, PresetNotFound, OperationalError) as exc:
        _raise_preset_http_error(exc)


@router.delete("/presets/{preset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_preset_route(
    preset_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Move a preset to the trash."""
    try:
        with engine.begin() as connection:
            delete_preset(connection, user, preset_id)
    except (PresetForbidden, PresetConflict, PresetNotFound, OperationalError) as exc:
        _raise_preset_http_error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/presets/{preset_id}/revisions/{revision}")
def get_preset_revision_route(
    preset_id: str,
    revision: int,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Return one readable immutable preset revision."""
    try:
        with engine.begin() as connection:
            return get_preset_revision(connection, user, preset_id, revision)
    except (PresetValidationError, PresetForbidden, PresetNotFound) as exc:
        _raise_preset_http_error(exc)
