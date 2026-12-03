"""Admin API for signed server updates."""

# IMPORTS
from datetime import datetime, timezone
from pathlib import Path
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

import marathon.packaging as packaging
from marathon.packaging import PackageError
from marathon.server.api.deps import get_engine, require_admin
from marathon.server.auth.sessions import AuthUser
from marathon.server import updates


# CONFIG
router = APIRouter(prefix="/update", tags=["update"], dependencies=[Depends(require_admin)])


# FUNC
def _update_directory(request: Request) -> Path:
    directory = getattr(request.app.state, "update_dir", None)
    return Path(directory) if directory is not None else updates.update_dir


def _requested_by(user: AuthUser) -> str:
    return user.email or user.display_name


@router.post("", status_code=202)
async def post_update(
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Accept, verify, and stage a signed update package."""
    if request.app.state.instance_role == "dev":
        raise HTTPException(status_code=409, detail="Im Dev-Server werden keine Updates eingespielt")

    directory = _update_directory(request)
    if (directory / "state.json").exists():
        raise HTTPException(status_code=409, detail="Ein Update läuft bereits")

    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > packaging.max_package_bytes:
                raise HTTPException(status_code=413, detail="Paket ist größer als 500 MB")
        except ValueError:
            pass

    directory.mkdir(parents=True, exist_ok=True)
    upload_path = directory / f"upload-{secrets.token_hex(8)}.part"
    size = 0
    try:
        with upload_path.open("wb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > packaging.max_package_bytes:
                    raise HTTPException(status_code=413, detail="Paket ist größer als 500 MB")
                target.write(chunk)
        try:
            await run_in_threadpool(
                updates.stage_update,
                engine,
                upload_path,
                request.app.state.trusted_keys,
                _requested_by(_admin),
                directory,
                datetime.now(timezone.utc),
            )
        except PackageError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except updates.UpdateConflict as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
    finally:
        upload_path.unlink(missing_ok=True)

    start_update_waiter = getattr(request.app.state, "start_update_waiter", None)
    if callable(start_update_waiter):
        result = start_update_waiter()
        if hasattr(result, "__await__"):
            await result
    return updates.update_status(directory)


@router.get("")
def get_update(request: Request, _admin: AuthUser = Depends(require_admin)) -> dict[str, Any]:
    """Return the installed version and update status."""
    return updates.update_status(_update_directory(request))


@router.delete("")
def delete_update(
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Cancel a waiting update and return the current update status."""
    try:
        return updates.cancel_update(engine, _update_directory(request))
    except updates.UpdateConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
