"""Admin API for the Dev server's Prod-client settings."""

# IMPORTS
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from marathon.server import prod_client_settings
from marathon.server.api.deps import require_admin
from marathon.server.auth.sessions import AuthUser
from marathon.server.config import default_config_file


# CONFIG
router = APIRouter(tags=["prod-client"])


# FUNC
def _config_file(request: Request) -> Path:
    """Return the configured main TOML file for this application."""
    return getattr(request.app.state, "config_file", default_config_file)


def _require_dev(request: Request) -> None:
    """Reject Prod-client administration outside a Dev server."""
    if request.app.state.instance_role != "dev":
        raise HTTPException(status_code=409, detail="Nur im Dev-Server verfügbar")


@router.get("/prod-client")
def get_prod_client(
    request: Request,
    _admin: AuthUser = Depends(require_admin),
) -> dict[str, str]:
    """Return the effective Prod-client settings."""
    _require_dev(request)
    return prod_client_settings.read_prod_client(_config_file(request))


@router.put("/prod-client")
def put_prod_client(
    request: Request,
    payload: object = Body(...),
    _admin: AuthUser = Depends(require_admin),
) -> dict[str, str]:
    """Validate and save the Prod-client settings."""
    _require_dev(request)
    config_file = _config_file(request)
    try:
        values = prod_client_settings.validate_prod_client(payload, config_file.parent.parent)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    try:
        prod_client_settings.write_prod_client(
            config_file, values["public_url"], values["root_ca_file"]
        )
    except prod_client_settings.ProdClientError as error:
        raise HTTPException(
            status_code=500,
            detail="Konfiguration konnte nicht gespeichert werden",
        ) from error
    return prod_client_settings.read_prod_client(config_file)
