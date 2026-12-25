"""Unified sharing, ownership, history, and edit-lock API."""

# IMPORTS
from time import monotonic
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError

from marathon.server.api.deps import current_user, get_engine
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.edit_locks import LockHeld, acquire_lock, break_lock, lock_status, release_lock
from marathon.server.db.object_access import (
    SharePolicy,
    ShareValidationError,
    apply_share_changes,
    entry_object_types,
    list_events,
    list_shares,
    log_event,
    log_intervention,
    owner_display,
    owner_record,
    object_types,
    share_object_types,
    prepare_entry_sharing,
    replace_shares,
    require_access,
    set_owner,
)
from marathon.server.db.workflow_reach import (
    WorkflowReachError, current_modules, require_usable_entries, revoke_unreachable_workflow_shares, workflow_entry_ids,
)


# CONFIG
app_name = "marathon-access-api"
app_version = "1.0"
router = APIRouter(tags=["access"])


# TYPES
class ShareInput(BaseModel):
    """A single user or global access grant."""

    user_id: str | None
    access: str


class SharesInput(BaseModel):
    """Replacement list of object access grants."""

    shares: list[ShareInput]


class OwnerInput(BaseModel):
    """New user owner, or null for admin-only ownership."""

    user_id: str | None


class BatchObjectInput(BaseModel):
    """A preset or profile included in a batch sharing change."""

    object_type: str
    object_id: str


class BatchSharesInput(BaseModel):
    """Targeted share changes applied to multiple objects atomically."""

    objects: list[BatchObjectInput]
    set: list[ShareInput]
    remove: list[str | None]


class SharesImpactInput(BatchSharesInput):
    """A batch share change and optional owner change for preview."""

    owner_user_id: str | None = None


# FUNC
def _prepare_object(
    connection: Connection,
    user: AuthUser,
    object_type: str,
    object_id: str,
    minimum: str,
    admin_only: bool = False,
    shares: bool = False,
) -> None:
    """Validate object type and visibility in the specified contract order."""
    supported_types = share_object_types if shares else object_types
    if object_type not in supported_types:
        raise HTTPException(status_code=404, detail="Unbekannter Objekttyp")
    if admin_only and not user.is_admin:
        raise HTTPException(status_code=403, detail="Nur für Admins")
    require_access(connection, user, object_type, object_id, minimum)


def _shares_response(connection: Connection, object_type: str, object_id: str) -> dict[str, Any]:
    return {
        "owner": owner_record(connection, object_type, object_id),
        "shares": list_shares(connection, object_type, object_id),
    }


def _entry_response(connection: Connection, object_type: str, object_id: str, policy: SharePolicy) -> dict[str, Any]:
    result = _shares_response(connection, object_type, object_id)
    if object_type == "preset":
        result["share_blocked"] = policy.share_blocked
    return result


def _put_entry_shares(
    connection: Connection, user: AuthUser, object_type: str, object_id: str, body: SharesInput,
) -> dict[str, Any]:
    policy = prepare_entry_sharing(connection, user, object_type, object_id, writing=True)
    replace_shares(connection, object_type, object_id, [share.model_dump() for share in body.shares])
    log_intervention(connection, user, object_type, object_id, "Freigaben geändert")
    removed = _revoke_changed_workflow_shares(connection, user, {object_type: {object_id}})
    if removed:
        _notify_object_shares(connection)
    return _entry_response(connection, object_type, object_id, policy)


def _require_workflow_reach(connection: Connection, workflow_id: str, recipients: list[str | None]) -> None:
    """Apply rule W for new workflow recipients before any change."""
    try:
        require_usable_entries(connection, recipients, workflow_entry_ids(current_modules(connection, workflow_id)))
    except WorkflowReachError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _raise_share_validation(error: ShareValidationError) -> None:
    raise HTTPException(status_code=422, detail=str(error)) from error


def _notify_object_shares(connection: Connection) -> None:
    connection.execute(text("SELECT pg_notify('marathon_changes', 'object_shares')"))


def _revoke_changed_workflow_shares(
    connection: Connection, user: AuthUser, entries: dict[str, set[str]],
) -> list[dict[str, Any]]:
    removed = revoke_unreachable_workflow_shares(connection, entries)
    for workflow_id in dict.fromkeys(item["workflow_id"] for item in removed):
        log_event(connection, user, "workflow", workflow_id, "Freigaben geändert")
    return removed


def _raise_share_lock_error(error: OperationalError) -> None:
    if getattr(error.orig, "sqlstate", None) not in {"55P03", "40P01"}:
        raise error
    raise HTTPException(
        status_code=409,
        detail="Die Freigaben werden gerade geändert. Versuche es erneut.",
    ) from error


def _validate_batch_shares(body: BatchSharesInput) -> None:
    """Reject invalid batch selections before opening a write transaction."""
    keys = [(item.object_type, item.object_id) for item in body.objects]
    if not 1 <= len(keys) <= 200 or any(kind not in entry_object_types for kind, _ in keys):
        raise HTTPException(status_code=422, detail="Ungültige Auswahl")
    if len(set(keys)) != len(keys):
        raise HTTPException(status_code=422, detail="Ungültige Auswahl")

    seen: set[str | None] = set()
    for share in body.set:
        if share.user_id in seen:
            raise HTTPException(status_code=422, detail=f"Nutzer doppelt: {share.user_id}")
        seen.add(share.user_id)
    for user_id in body.remove:
        if user_id in seen:
            raise HTTPException(status_code=422, detail=f"Nutzer doppelt: {user_id}")
        seen.add(user_id)
    for share in body.set:
        if share.access != "use":
            raise HTTPException(status_code=422, detail=f"Ungültige Freigabestufe: {share.access}")


# ROUTES
@router.post("/access/shares/batch")
def post_batch_shares(
    body: BatchSharesInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    _validate_batch_shares(body)
    try:
        with engine.begin() as connection:
            deadline = monotonic() + 5.0
            policies: dict[tuple[str, str], SharePolicy] = {}
            for item in sorted(body.objects, key=lambda value: (value.object_type, value.object_id)):
                remaining_ms = int((deadline - monotonic()) * 1000)
                if remaining_ms <= 0:
                    raise HTTPException(
                        status_code=409,
                        detail="Die Freigaben werden gerade geändert. Versuche es erneut.",
                    )
                policies[(item.object_type, item.object_id)] = prepare_entry_sharing(
                    connection, user, item.object_type, item.object_id, writing=True,
                    lock_timeout=f"{remaining_ms}ms",
                )

            results = []
            entries = {kind: set() for kind in entry_object_types}
            for item in body.objects:
                policy = policies[(item.object_type, item.object_id)]
                apply_share_changes(
                    connection, item.object_type, item.object_id, [share.model_dump() for share in body.set], body.remove,
                )
                log_intervention(connection, user, item.object_type, item.object_id, "Freigaben geändert")
                entries[item.object_type].add(item.object_id)
                results.append(_entry_response(connection, item.object_type, item.object_id, policy))
            _revoke_changed_workflow_shares(connection, user, entries)
            _notify_object_shares(connection)
        return {"objects": results}
    except ShareValidationError as error:
        _raise_share_validation(error)
    except OperationalError as error:
        _raise_share_lock_error(error)


@router.post("/access/shares/impact")
def post_shares_impact(
    body: SharesImpactInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    _validate_batch_shares(body)
    if body.owner_user_id is not None and not user.is_admin:
        raise HTTPException(status_code=403, detail="Nur für Admins")

    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                deadline = monotonic() + 5.0
                for item in sorted(body.objects, key=lambda value: (value.object_type, value.object_id)):
                    remaining_ms = int((deadline - monotonic()) * 1000)
                    if remaining_ms <= 0:
                        raise HTTPException(
                            status_code=409,
                            detail="Die Freigaben werden gerade geändert. Versuche es erneut.",
                        )
                    prepare_entry_sharing(
                        connection, user, item.object_type, item.object_id, writing=True,
                        lock_timeout=f"{remaining_ms}ms",
                    )

                if body.owner_user_id is not None:
                    for item in body.objects:
                        set_owner(connection, item.object_type, item.object_id, body.owner_user_id)
                for item in body.objects:
                    apply_share_changes(
                        connection, item.object_type, item.object_id,
                        [share.model_dump() for share in body.set], body.remove,
                    )
                entries = {kind: set() for kind in entry_object_types}
                for item in body.objects:
                    entries[item.object_type].add(item.object_id)
                removed = revoke_unreachable_workflow_shares(connection, entries)
            finally:
                if transaction.is_active:
                    transaction.rollback()
        return {"workflow_shares": removed}
    except ShareValidationError as error:
        _raise_share_validation(error)
    except OperationalError as error:
        _raise_share_lock_error(error)


@router.get("/access/{object_type}/{object_id}/shares")
def get_shares(
    object_type: str,
    object_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    with engine.begin() as connection:
        if object_type in entry_object_types:
            policy = prepare_entry_sharing(connection, user, object_type, object_id)
            return _entry_response(connection, object_type, object_id, policy)
        _prepare_object(connection, user, object_type, object_id, "owner", shares=True)
        return _shares_response(connection, object_type, object_id)


@router.put("/access/{object_type}/{object_id}/shares")
def put_shares(
    object_type: str,
    object_id: str,
    body: SharesInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    if object_type in entry_object_types:
        try:
            with engine.begin() as connection:
                return _put_entry_shares(connection, user, object_type, object_id, body)
        except ShareValidationError as error:
            _raise_share_validation(error)
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) not in {"55P03", "40P01"}:
                raise
            raise HTTPException(status_code=409, detail="Die Freigaben werden gerade geändert. Versuche es erneut.") from error
    with engine.begin() as connection:
        _prepare_object(connection, user, object_type, object_id, "owner", shares=True)
        previous = {share["user_id"] for share in list_shares(connection, object_type, object_id)}
        try:
            replace_shares(
                connection,
                object_type,
                object_id,
                [share.model_dump() for share in body.shares],
            )
        except ShareValidationError as error:
            _raise_share_validation(error)
        _require_workflow_reach(connection, object_id, [share.user_id for share in body.shares if share.user_id not in previous])
        log_intervention(connection, user, object_type, object_id, "Freigaben geändert")
        return _shares_response(connection, object_type, object_id)


@router.put("/access/{object_type}/{object_id}/owner")
def put_owner(
    object_type: str,
    object_id: str,
    body: OwnerInput,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    try:
        with engine.begin() as connection:
            _prepare_object(connection, user, object_type, object_id, "owner", admin_only=True, shares=True)
            policy = None
            if object_type in entry_object_types:
                policy = prepare_entry_sharing(connection, user, object_type, object_id, writing=True)
            old_owner = owner_record(connection, object_type, object_id)
            set_owner(connection, object_type, object_id, body.user_id)
            new_owner = owner_record(connection, object_type, object_id)
            if object_type == "workflow" and body.user_id is not None:
                _require_workflow_reach(connection, object_id, [body.user_id])
            log_event(
                connection, user, object_type, object_id,
                f"Besitzer geändert: {owner_display(old_owner)} → {owner_display(new_owner)}",
            )
            if object_type in entry_object_types:
                removed = _revoke_changed_workflow_shares(connection, user, {object_type: {object_id}})
                if removed:
                    _notify_object_shares(connection)
                return _entry_response(connection, object_type, object_id, policy)
            return _shares_response(connection, object_type, object_id)
    except ShareValidationError as error:
        _raise_share_validation(error)
    except OperationalError as error:
        _raise_share_lock_error(error)


@router.get("/access/{object_type}/{object_id}/events")
def get_events(
    object_type: str,
    object_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    with engine.begin() as connection:
        _prepare_object(connection, user, object_type, object_id, "owner")
        return {"events": list_events(connection, object_type, object_id)}


@router.post("/access/{object_type}/{object_id}/lock")
def post_lock(
    object_type: str,
    object_id: str,
    request: Request,
    token: str | None = Header(default=None, alias="X-Edit-Lock"),
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    with engine.begin() as connection:
        _prepare_object(connection, user, object_type, object_id, "edit")
        try:
            return acquire_lock(
                connection,
                user,
                object_type,
                object_id,
                token,
                request.app.state.edit_lock.ttl_s,
            )
        except LockHeld as error:
            raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/access/{object_type}/{object_id}/lock")
def get_lock(
    object_type: str,
    object_id: str,
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    with engine.begin() as connection:
        _prepare_object(connection, user, object_type, object_id, "view")
        return lock_status(connection, object_type, object_id)


@router.delete("/access/{object_type}/{object_id}/lock", status_code=status.HTTP_204_NO_CONTENT)
def delete_lock(
    object_type: str,
    object_id: str,
    force: bool = False,
    token: str | None = Header(default=None, alias="X-Edit-Lock"),
    user: AuthUser = Depends(current_user),
    engine: Engine = Depends(get_engine),
) -> Response:
    with engine.begin() as connection:
        _prepare_object(connection, user, object_type, object_id, "view", admin_only=force)
        if not force:
            release_lock(connection, object_type, object_id, token)
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        broken = break_lock(connection, object_type, object_id)
        if broken is not None and not broken["expired"] and broken["user_id"] != user.id:
            log_event(
                connection,
                user,
                object_type,
                object_id,
                f"Bearbeitungssperre von {broken['name']} aufgehoben",
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
