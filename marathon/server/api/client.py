"""Public worker-client downloads and authenticated worker tool files."""

# IMPORTS
import json
from pathlib import Path
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from starlette.types import Receive, Scope, Send

from marathon.common.client_tag import ClientTagError, build_tag, tagged_client
from marathon.server import client_tools, config
from marathon.server.worker_auth import require_worker


# CONFIG
client_router = APIRouter(prefix="/client", tags=["client"])
tools_router = APIRouter(
    prefix="/worker/tools", tags=["worker"], dependencies=[Depends(require_worker)]
)
_client_file_name = "MarathonWorker-Setup.exe"
_client_executable = "MarathonWorker.exe"
_client_build_message = "Worker-Client fehlt. Er kommt mit dem nächsten Update-Paket."
_client_root_ca_message = "Stammzertifikat des Servers fehlt – Marathon neu starten"
_tool_missing_message = "Zusatzprogramm nicht gefunden"
_client_media_type = "application/vnd.microsoft.portable-executable"


class _ClosingClientResponse(StreamingResponse):
    """Close the source iterator when a client interrupts its download."""

    def __init__(self, content: Iterator[bytes], **kwargs: Any) -> None:
        self._source_iterator = content
        super().__init__(content, **kwargs)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            close = getattr(self._source_iterator, "close", None)
            if callable(close):
                close()


# FUNC
def read_client_info(directory: Path) -> dict[str, str] | None:
    """Read client metadata when both the executable and metadata are available."""
    if not (directory / _client_executable).is_file():
        return None

    try:
        payload: Any = json.loads((directory / "client.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None

    fields = ("version", "sha256")
    if any(not isinstance(payload.get(field), str) for field in fields):
        return None
    return {field: payload[field] for field in fields}


def client_update_offer(request: Request) -> dict[str, str] | None:
    """Return update metadata for the available worker package."""
    info = read_client_info(config.client_package_dir)
    if info is None:
        return None
    return {
        "version": info["version"],
        "url": "/api/v1/client/package",
        "sha256": info["sha256"],
    }


def _root_certificate_available(request: Request) -> bool:
    return not request.app.state.proxy_builtin or config.caddy_root_cert.is_file()


def _server_data(request: Request) -> tuple[str, str]:
    proxy_settings = request.app.state.proxy_settings
    server_url = (
        proxy_settings.public_url if proxy_settings is not None else str(request.base_url).rstrip("/")
    )
    if not request.app.state.proxy_builtin:
        return server_url, ""
    try:
        root_ca_pem = config.caddy_root_cert.read_text(encoding="utf-8")
    except OSError as error:
        raise HTTPException(status_code=503, detail=_client_root_ca_message) from error
    return server_url, root_ca_pem


@client_router.get("")
def get_client_info(request: Request) -> dict[str, bool | str | None]:
    """Report whether a worker installer and required server certificate are available."""
    info = read_client_info(config.client_package_dir)
    if info is None:
        return {
            "available": False,
            "version": None,
            "file_name": _client_file_name,
            "detail": _client_build_message,
        }
    if not _root_certificate_available(request):
        return {
            "available": False,
            "version": info["version"],
            "file_name": _client_file_name,
            "detail": _client_root_ca_message,
        }
    return {
        "available": True,
        "version": info["version"],
        "file_name": _client_file_name,
        "detail": None,
    }


@client_router.get("/download")
def download_client(request: Request) -> StreamingResponse:
    """Return a streamed installer tagged with this server's connection data."""
    directory = config.client_package_dir
    info = read_client_info(directory)
    if info is None:
        raise HTTPException(status_code=404, detail=_client_build_message)
    if not _root_certificate_available(request):
        raise HTTPException(status_code=503, detail=_client_root_ca_message)

    server_url, root_ca_pem = _server_data(request)
    try:
        tag = build_tag(server_url, root_ca_pem)
    except ValueError as error:
        raise HTTPException(
            status_code=500,
            detail=f"Worker-Client lässt sich nicht kennzeichnen: {error}",
        ) from error
    try:
        total_size, chunks = tagged_client(directory / _client_executable, tag)
    except ClientTagError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error

    return _ClosingClientResponse(
        chunks,
        media_type=_client_media_type,
        headers={
            "Content-Length": str(total_size),
            "Content-Disposition": f'attachment; filename="{_client_file_name}"',
        },
    )


@client_router.get("/package")
def download_client_package() -> FileResponse:
    """Return the untagged worker executable used for updates."""
    directory = config.client_package_dir
    if read_client_info(directory) is None:
        raise HTTPException(status_code=404, detail=_client_build_message)
    return FileResponse(
        directory / _client_executable,
        filename=_client_executable,
        media_type=_client_media_type,
    )


@tools_router.get("")
def get_worker_tools() -> dict[str, list[dict[str, Any]]]:
    """Return the installed tool manifest for an authenticated worker."""
    return {"tools": client_tools.tool_manifest(client_tools.tools_root)}


@tools_router.get("/{name}/files/{path:path}")
def download_worker_tool(name: str, path: str) -> FileResponse:
    """Return a validated tool file to an authenticated worker."""
    file_path = client_tools.tool_file(name, path, client_tools.tools_root)
    if file_path is None:
        raise HTTPException(status_code=404, detail=_tool_missing_message)
    return FileResponse(file_path, media_type="application/octet-stream")
