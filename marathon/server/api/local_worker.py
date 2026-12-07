"""API endpoints for detecting a local worker and linking its browser."""

# IMPORTS
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from marathon.server.api.deps import get_engine
from marathon.server.db.queries import get_worker
from marathon.server.local_worker import (
    create_local_link,
    create_presence_token,
    exchange_local_link,
    local_cookie,
    request_local_worker,
)
from marathon.server.worker_auth import require_worker


# CONFIG
router = APIRouter(tags=["local-worker"])
worker_router = APIRouter(prefix="/worker", tags=["local-worker"])
exchange_router = APIRouter(tags=["local-worker"])
local_worker_error = "Kein Marathon-Client auf diesem Rechner erkannt"
link_error = "Link ungültig oder abgelaufen. Bitte im Tray-Menü erneut „Mit diesem Browser verbinden“ wählen."


# MODELS
class LocalLinkTokenInput(BaseModel):
    """One-time link token submitted by the browser."""

    token: str = ""


# FUNC
@worker_router.post("/presence-token")
def post_presence_token(
    worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Issue a reusable 300-second presence token for the authenticated worker."""
    with engine.begin() as connection:
        token, expires_at = create_presence_token(connection, worker_id, datetime.now(timezone.utc))
    return {"presence_token": token, "expires_at": expires_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}


@worker_router.post("/local-link")
def post_local_link(
    request: Request,
    worker_id: str = Depends(require_worker),
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Create a one-time tray URL that links this worker to a browser."""
    with engine.begin() as connection:
        token = create_local_link(connection, worker_id, datetime.now(timezone.utc))
    settings = request.app.state.proxy_settings
    public_url = settings.public_url if settings is not None else str(request.base_url).rstrip("/")
    return {"url": f"{public_url}/worker-presence?token={token}"}


@router.get("/local-worker")
def get_local_worker(request: Request, engine: Engine = Depends(get_engine)) -> dict:
    """Return the worker identified by a presence token or local browser cookie."""
    with engine.begin() as connection:
        worker_id = request_local_worker(request, connection, datetime.now(timezone.utc))
        worker = get_worker(connection, worker_id) if worker_id is not None else None
    if worker is None:
        raise HTTPException(status_code=404, detail=local_worker_error)
    return {
        "worker_id": worker["id"],
        "worker_name": worker["name"],
        "online": worker["online"],
        "status": worker["status"],
        "approved": worker["approved"],
    }


@exchange_router.post("/local-worker/exchange")
def post_local_worker_exchange(
    payload: LocalLinkTokenInput,
    request: Request,
    response: Response,
    engine: Engine = Depends(get_engine),
) -> dict[str, str]:
    """Exchange a one-time tray link for a worker-bound browser cookie."""
    session_hours = request.app.state.worker_client.control_session_hours
    with engine.begin() as connection:
        session = exchange_local_link(connection, payload.token, datetime.now(timezone.utc), session_hours)
        if session is None:
            raise HTTPException(status_code=401, detail=link_error)
        worker_id, session_token = session
        worker = get_worker(connection, worker_id)
        if worker is None:
            raise HTTPException(status_code=401, detail=link_error)
    response.set_cookie(
        key=local_cookie,
        value=session_token,
        max_age=session_hours * 3600,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return {"worker_id": worker_id, "worker_name": worker["name"]}
