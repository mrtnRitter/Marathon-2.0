"""Profile API for reading, creating, revising, and deleting profiles."""

# IMPORTS
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.profile_writes import (
    ProfileForbidden,
    ProfileNotFound,
    ProfileValidationError,
    create_profile,
    delete_profile,
    get_profile,
    get_profile_revision,
    list_profiles,
    profile_refs,
    update_profile,
    validate_profile_values,
)


# CONFIG
app_name = "marathon-profiles-api"
app_version = "1.0"
router = APIRouter(tags=["profiles"])


# TYPES
class ProfileInput(BaseModel):
    """Values required to create a profile."""

    module_type_id: str
    kind: str
    name: str
    values: dict[str, Any]


class ProfileValidationInput(BaseModel):
    """Values to validate without creating a profile."""
    module_type_id: str
    kind: str
    values: dict[str, Any]


class ProfileUpdate(BaseModel):
    """Mutable profile fields."""

    name: str
    values: dict[str, Any]


# FUNC
def _not_found(error: ProfileNotFound) -> None:
    raise HTTPException(status_code=404, detail=str(error)) from error


def _forbidden(error: ProfileForbidden) -> None:
    raise HTTPException(status_code=403, detail=str(error)) from error


def _validation(error: ProfileValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": str(error), "errors": error.errors},
    )


def _profile_action(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except ProfileNotFound as error:
        _not_found(error)
    except ProfileForbidden as error:
        _forbidden(error)
    except ProfileValidationError as error:
        return _validation(error)


# ROUTES
@router.get("/profiles")
def get_profiles(
    module_type_id: str | None = None,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """List profiles the current user may use."""
    with engine.begin() as connection:
        return {"profiles": list_profiles(connection, user, module_type_id)}


@router.get("/profiles/refs")
def get_profile_refs(
    ids: str = "",
    _user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Any:
    """Return display metadata for up to 200 supplied profile IDs."""
    profile_ids = [value.strip() for value in ids.split(",") if value.strip()]
    if len(profile_ids) > 200:
        return JSONResponse(status_code=422, content={"detail": "Zu viele Kennungen"})
    with engine.begin() as connection:
        return {"refs": profile_refs(connection, profile_ids)}


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
def post_profile(
    body: ProfileInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Any:
    """Create a profile owned by the current user."""
    with engine.begin() as connection:
        result = _profile_action(
            create_profile,
            connection,
            user,
            module_type_id=body.module_type_id,
            kind=body.kind,
            name=body.name,
            values=body.values,
        )
    if isinstance(result, JSONResponse):
        return result
    return result


@router.post("/profiles/validate")
def post_profile_validation(
    body: ProfileValidationInput,
    _user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Any:
    """Return field errors without writing a profile."""
    with engine.connect() as connection:
        try:
            errors = validate_profile_values(connection, body.module_type_id, body.kind, body.values)
        except ProfileValidationError as error:
            return _validation(error)
    return {"errors": errors}


@router.get("/profiles/{profile_id}")
def get_profile_by_id(
    profile_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Any:
    """Return a profile the current user may use."""
    with engine.begin() as connection:
        return _profile_action(get_profile, connection, user, profile_id)


@router.put("/profiles/{profile_id}")
def put_profile(
    profile_id: str,
    body: ProfileUpdate,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Any:
    """Update an owned profile and return its current revision."""
    with engine.begin() as connection:
        return _profile_action(
            update_profile,
            connection,
            user,
            profile_id,
            name=body.name,
            values=body.values,
        )


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_profile_by_id(
    profile_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Response:
    """Move an owned profile to the trash."""
    with engine.begin() as connection:
        try:
            delete_profile(connection, user, profile_id)
        except ProfileNotFound as error:
            _not_found(error)
        except ProfileForbidden as error:
            _forbidden(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/profiles/{profile_id}/revisions/{revision}")
def get_profile_revision_by_id(
    profile_id: str,
    revision: int,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Any:
    """Return a readable immutable profile revision."""
    with engine.begin() as connection:
        return _profile_action(get_profile_revision, connection, user, profile_id, revision)
