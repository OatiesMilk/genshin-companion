from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.config import Settings
from app.schemas.health import (
    HealthResponse,
    UpdateCheckResponse,
    UpdateInstallStatusResponse,
)
from app.security import require_local_action
from app.services.updates import UpdateCheckService, UpdateInstallError

router = APIRouter(prefix="/api", tags=["health"])

ACTIVE_MODULES = ["notes", "planner", "timers"]


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    db = getattr(request.app.state, "db", None)
    health_status = "ok" if db is not None else "degraded"
    return HealthResponse(
        status=health_status,
        mock_mode=settings.MOCK_MODE,
        active_modules=list(ACTIVE_MODULES),
    )


@router.get("/app/update-check", response_model=UpdateCheckResponse)
async def check_app_update(
    request: Request,
    force: bool = Query(default=False),
) -> UpdateCheckResponse:
    update_service: UpdateCheckService = request.app.state.update_service
    return await update_service.check_for_updates(force=force)


@router.get("/app/update-status", response_model=UpdateInstallStatusResponse)
async def get_app_update_status(request: Request) -> UpdateInstallStatusResponse:
    update_service: UpdateCheckService = request.app.state.update_service
    return update_service.get_install_status()


@router.post(
    "/app/update-download",
    response_model=UpdateInstallStatusResponse,
    dependencies=[Depends(require_local_action("updater"))],
)
async def start_app_update_download(request: Request) -> UpdateInstallStatusResponse:
    update_service: UpdateCheckService = request.app.state.update_service
    try:
        return await update_service.start_download()
    except UpdateInstallError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/app/update-apply",
    response_model=UpdateInstallStatusResponse,
    dependencies=[Depends(require_local_action("updater"))],
)
async def apply_app_update(request: Request) -> UpdateInstallStatusResponse:
    update_service: UpdateCheckService = request.app.state.update_service
    try:
        return await update_service.apply_staged_update()
    except UpdateInstallError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
