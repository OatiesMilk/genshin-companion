from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.config import Settings
from app.paths import is_frozen
from app.schemas.health import (
    HealthResponse,
    UpdateCheckResponse,
    UpdateInstallStatusResponse,
)
from app.services.updates import UpdateCheckService, UpdateInstallError

router = APIRouter(prefix="/api", tags=["health"])

ACTIVE_MODULES = ["notes", "planner", "timers"]


def _normalize_origin(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().rstrip("/")
    if not cleaned or cleaned.lower() == "null":
        return None
    parsed = urlsplit(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _build_trusted_updater_origins(request: Request) -> set[str]:
    trusted: set[str] = set()
    scheme = (request.url.scheme or "http").lower()
    netloc = (request.url.netloc or "").lower()
    if netloc:
        trusted.add(f"{scheme}://{netloc}")

    hostname = (request.url.hostname or "").lower()
    port = request.url.port
    port_suffix = f":{port}" if port is not None else ""
    if hostname in {"127.0.0.1", "localhost"}:
        trusted.add(f"{scheme}://127.0.0.1{port_suffix}")
        trusted.add(f"{scheme}://localhost{port_suffix}")

    if not is_frozen():
        settings: Settings = request.app.state.settings
        for entry in settings.cors_origins_list:
            normalized = _normalize_origin(entry)
            if normalized:
                trusted.add(normalized)
    return trusted


def _verify_updater_request(request: Request) -> None:
    """Reject cross-origin / cross-port / simple-form requests before triggering updates."""
    trusted = _build_trusted_updater_origins(request)

    raw_origin = request.headers.get("origin")
    if raw_origin is not None:
        normalized_origin = _normalize_origin(raw_origin)
        if not normalized_origin or normalized_origin not in trusted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Untrusted request origin.",
            )
    else:
        raw_referer = request.headers.get("referer")
        if raw_referer is not None:
            normalized_referer = _normalize_origin(raw_referer)
            if not normalized_referer or normalized_referer not in trusted:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Untrusted request referer.",
                )

    sec_fetch_site = request.headers.get("sec-fetch-site")
    if sec_fetch_site is not None:
        site_val = sec_fetch_site.strip().lower()
        if site_val == "cross-site" or (is_frozen() and site_val not in {"same-origin", "none"}):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-site updater requests are blocked.",
            )

    action_header = request.headers.get("x-genshin-companion-action", "").strip().lower()
    if action_header != "updater":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing required updater action header.",
        )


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


@router.post("/app/update-download", response_model=UpdateInstallStatusResponse)
async def start_app_update_download(request: Request) -> UpdateInstallStatusResponse:
    _verify_updater_request(request)
    update_service: UpdateCheckService = request.app.state.update_service
    try:
        return await update_service.start_download()
    except UpdateInstallError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post("/app/update-apply", response_model=UpdateInstallStatusResponse)
async def apply_app_update(request: Request) -> UpdateInstallStatusResponse:
    _verify_updater_request(request)
    update_service: UpdateCheckService = request.app.state.update_service
    try:
        return await update_service.apply_staged_update()
    except UpdateInstallError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
