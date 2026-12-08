from __future__ import annotations

from fastapi import APIRouter, Request

from app.config import Settings
from app.schemas.health import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])

ACTIVE_MODULES = ["notes", "planner", "timers"]


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    db = getattr(request.app.state, "db", None)
    status = "ok" if db is not None else "degraded"
    return HealthResponse(
        status=status,
        mock_mode=settings.MOCK_MODE,
        active_modules=list(ACTIVE_MODULES),
    )
