"""Versioned API routers with centralized browser-session protection."""

from fastapi import APIRouter, Depends

from marathon.server.api import (
    access, assets, auth, backup, bug_report, client, detail, events, fs, local_fs, local_worker,
    microsoft365, presets, profiles, read, report, settings, system, trash, update, users,
    worker, worker_control, worker_enroll, workers, workflow_bind, workflows,
)
from marathon.server.api.deps import current_user

api_prefix = "/api/v1"

protected_router = APIRouter(dependencies=[Depends(current_user)])
for router in (
    access.router, assets.router, backup.router, bug_report.router, detail.router, events.router, fs.router,
    presets.router, profiles.router,
    read.router, report.router, settings.router, microsoft365.router, update.router, workers.router, workflows.router,
    users.router, trash.router, local_worker.router, local_fs.router, workflow_bind.router,
):
    protected_router.include_router(router)

# Authentication and worker-token endpoints retain their own independent guards.
api_routers = (protected_router, system.router, worker_enroll.router, client.client_router, client.tools_router, worker_control.link_router, local_worker.worker_router, worker_control.router, local_worker.exchange_router, worker.router, auth.router)
