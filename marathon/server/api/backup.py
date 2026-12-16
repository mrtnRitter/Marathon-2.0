"""Admin API for server backups."""

# IMPORTS
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, StrictBool, StrictInt
from sqlalchemy.engine import Engine

from marathon.server import backup_settings
from marathon.server.api.deps import get_engine, require_admin
from marathon.server.auth.sessions import AuthUser
from marathon.server.backup import BackupConflict
from marathon.server.restore_prepare import RestoreConflict, RestoreInputError


# CONFIG
router = APIRouter(
    prefix="/backup",
    tags=["backup"],
    dependencies=[Depends(require_admin)],
)


# FUNC
class BackupSettingsInput(BaseModel):
    """Backup settings supplied by an administrator."""

    path: str
    every: StrictInt | None
    unit: str | None
    start: datetime | None
    keep: StrictInt


class BackupPasswordInput(BaseModel):
    """A new backup password supplied by an administrator."""

    password: str


class RestoreInput(BaseModel):
    """A backup restore request supplied by an administrator."""

    path: str
    password: str
    restore_settings: StrictBool
    restore_data: StrictBool
    use_password: StrictBool


@router.get("")
def backup_status(request: Request, engine: Engine = Depends(get_engine)) -> dict[str, Any]:
    """Return saved backup settings, automatic status, and runner state."""
    with engine.connect() as connection:
        settings_value = backup_settings.get_backup_settings(connection)
    password_set = backup_settings.backup_password_is_set()
    runner_status = request.app.state.backup_runner.status()
    return {
        "settings": settings_value,
        "password_set": password_set,
        "auto": backup_settings.auto_status(settings_value, password_set),
        "next_run_at": runner_status["next_run_at"],
        "running": runner_status["running"],
        "last_result": runner_status["last_result"],
        **request.app.state.restore_preparer.status(),
    }


@router.put("/settings")
def put_backup_settings(
    payload: BackupSettingsInput,
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Validate and save backup settings, then refresh the runner schedule."""
    try:
        values = backup_settings.normalize_backup_settings(payload.model_dump())
        if values["path"]:
            backup_settings.check_backup_dir(values["path"], engine=engine)
    except backup_settings.BackupSettingsError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    with engine.begin() as connection:
        backup_settings.save_backup_settings(
            connection,
            values,
            check_dir=lambda _path: None,
        )
    request.app.state.backup_runner.notify_settings_changed()
    return backup_status(request, engine)


@router.put("/password")
def put_backup_password(
    payload: BackupPasswordInput,
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Store a new backup password and refresh runner configuration."""
    try:
        backup_settings.write_backup_password(payload.password)
    except backup_settings.BackupSettingsError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    request.app.state.backup_runner.notify_settings_changed()
    return backup_status(request, engine)


@router.delete("/password")
def delete_backup_password(
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Remove the saved backup password and refresh runner configuration."""
    backup_settings.backup_password_file.unlink(missing_ok=True)
    request.app.state.backup_runner.notify_settings_changed()
    return backup_status(request, engine)


@router.post("/run", status_code=status.HTTP_202_ACCEPTED)
def post_backup_run(
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Request a manual backup, returning the updated status."""
    try:
        request.app.state.backup_runner.request_run()
    except BackupConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return backup_status(request, engine)


class RestoreCheckInput(BaseModel):
    """A backup file path to validate before restoring."""

    path: str


@router.post("/restore/check")
def post_backup_restore_check(
    payload: RestoreCheckInput,
    request: Request,
    _admin: AuthUser = Depends(require_admin),
) -> dict[str, Any]:
    """Read backup metadata and verify its role and version."""
    try:
        return request.app.state.restore_preparer.check_file(payload.path)
    except RestoreInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/restore", status_code=status.HTTP_202_ACCEPTED)
def post_backup_restore(
    payload: RestoreInput,
    request: Request,
    _admin: AuthUser = Depends(require_admin),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    """Validate a restore request and prepare it in the background."""
    try:
        request.app.state.restore_preparer.start(
            path=payload.path,
            password=payload.password,
            restore_settings=payload.restore_settings,
            restore_data=payload.restore_data,
            use_password=payload.use_password,
            requested_by=_admin.email or _admin.display_name,
        )
    except RestoreConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RestoreInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return backup_status(request, engine)
