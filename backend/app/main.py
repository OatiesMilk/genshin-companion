from __future__ import annotations

import asyncio
import os
from contextlib import ExitStack, asynccontextmanager, contextmanager, suppress

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import paths
from app.config import Settings, get_settings
from app.db import Database
from app.paths import (
    APP_VERSION,
    ensure_packaged_map_assets,
    get_frontend_dist_dir,
)
from app.routers import (
    WebSocketHub,
    artifacts_router,
    health_router,
    map_router,
    notes_router,
    planner_router,
    timers_router,
    ws_router,
)
from app.routers.artifacts import run_hotkey_scan
from app.routers.settings_backup import router as settings_backup_router
from app.security import LocalSecurityMiddleware
from app.services.hotkey import HotkeyListener
from app.services.hoyolab import HoyolabService
from app.services.map_pins import ensure_default_map_pins_seeded
from app.services.map_sync import MapAssetSyncService
from app.services.minimap_cv import MinimapTrackerService
from app.services.ocr_scorer import ArtifactService, warm_ocr_engine
from app.services.overlay import OverlayController
from app.services.updates import UpdateCheckService


def create_app(
    settings: Settings | None = None,
    *,
    hoyolab_service: HoyolabService | None = None,
    update_service: UpdateCheckService | None = None,
    map_sync_service: MapAssetSyncService | None = None,
    ws_interval_seconds: float = 60.0,
    enable_hotkey: bool | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if paths.is_frozen():
            ensure_packaged_map_assets()
        db = Database(resolved_settings.resolved_database_path)
        await db.connect()
        await ensure_default_map_pins_seeded(db.connection)

        ws_hub = WebSocketHub()
        notes_service = hoyolab_service or HoyolabService(resolved_settings)
        artifact_service = ArtifactService(resolved_settings)
        artifact_scan_lock = asyncio.Lock()
        resolved_map_sync = map_sync_service or MapAssetSyncService(resolved_settings)
        resolved_map_sync.recover_interrupted_commit()
        overlay = OverlayController(getattr(application.state, "desktop_id", ""), resolved_settings)
        application.state.overlay = overlay
        application.state.loop = asyncio.get_running_loop()
        tracker_service = MinimapTrackerService(
            resolved_settings,
            ws_hub,
            overlay_rect=overlay.visible_rect if overlay.window else None,
            ensure_teyvat_ready=resolved_map_sync.recover_interrupted_commit,
        )
        app_update_service = update_service or UpdateCheckService(resolved_settings)

        application.state.settings = resolved_settings
        application.state.db = db
        application.state.ws_hub = ws_hub
        application.state.hoyolab_service = notes_service
        application.state.artifact_service = artifact_service
        application.state.artifact_scan_lock = artifact_scan_lock
        application.state.tracker_service = tracker_service
        application.state.update_service = app_update_service
        application.state.map_sync_service = resolved_map_sync

        should_enable_hotkey = (
            enable_hotkey
            if enable_hotkey is not None
            else (resolved_settings.ENABLE_HOTKEY and "PYTEST_CURRENT_TEST" not in os.environ)
        )
        hotkey_listener: HotkeyListener | None = None
        if should_enable_hotkey:
            loop = asyncio.get_running_loop()

            async def _on_hotkey() -> None:
                await run_hotkey_scan(
                    artifact_service=artifact_service,
                    scan_lock=artifact_scan_lock,
                    db=db,
                    ws_hub=ws_hub,
                )

            hotkey_listener = HotkeyListener(
                resolved_settings.ARTIFACT_HOTKEY,
                _on_hotkey,
                loop,
            )
            hotkey_listener.start()

        application.state.hotkey_listener = hotkey_listener

        @contextmanager
        def prepare_hotkeys(updated: Settings, fields: set[str]):
            nonlocal hotkey_listener
            if not fields.intersection({"ARTIFACT_HOTKEY", "OVERLAY_HOTKEY", "OVERLAY_ENABLED"}):
                yield
                return
            current = [item for item in (hotkey_listener, overlay.listener) if item]
            registered = {item.hotkey: item for item in current if item.is_registered}
            with ExitStack() as rollback:
                def reserve(key: str, hotkey_id: int) -> HotkeyListener:
                    if key in registered:
                        return registered[key]
                    item = HotkeyListener(
                        key, None, asyncio.get_running_loop(), hotkey_id=hotkey_id
                    )
                    rollback.callback(item.stop)
                    if not item.start() or not item.is_registered:
                        raise HTTPException(
                            409, detail=f"Windows could not register {key}. Choose a free hotkey."
                        )
                    return item

                artifact = hotkey_listener
                if artifact and "ARTIFACT_HOTKEY" in fields:
                    artifact = reserve(updated.ARTIFACT_HOTKEY, 1)
                pop = None
                if overlay.window and updated.OVERLAY_ENABLED and not updated.MOCK_MODE:
                    pop = reserve(updated.OVERLAY_HOTKEY, 2)
                # Keep the old callbacks and reservations until the atomic settings write succeeds.
                yield
                if artifact:
                    artifact.bind(_on_hotkey, 0.75)
                if pop:
                    pop.bind(overlay.toggle, 0.25)
                hotkey_listener = application.state.hotkey_listener = artifact
                overlay.listener = pop
                rollback.pop_all()
            for item in current:
                if item is not artifact and item is not pop:
                    item.stop()

        application.state.prepare_hotkeys = prepare_hotkeys

        async def maintain_overlay() -> None:
            while True:
                overlay.refresh(application.state.settings)
                await asyncio.sleep(0.75)

        # Pre-initialize and warm up RapidOCR before advertising server readiness
        await asyncio.to_thread(warm_ocr_engine)

        overlay_task = asyncio.create_task(maintain_overlay()) if overlay.window else None
        ws_task = asyncio.create_task(
            ws_hub.run_periodic_loop(
                notes_service,
                resolved_settings,
                interval_seconds=ws_interval_seconds,
            )
        )
        try:
            yield
        finally:
            if overlay_task:
                overlay_task.cancel()
                with suppress(asyncio.CancelledError):
                    await overlay_task
            overlay.close()
            await resolved_map_sync.aclose()
            await app_update_service.aclose()
            await tracker_service.stop()
            if hotkey_listener is not None:
                hotkey_listener.stop()
            ws_task.cancel()
            with suppress(asyncio.CancelledError):
                await ws_task
            await db.close()

    frozen_mode = paths.is_frozen()
    application = FastAPI(
        title="Genshin Companion API",
        version=APP_VERSION,
        description="Passive, read-only dual-monitor companion backend (Milestones 1, 2 & 3).",
        lifespan=lifespan,
        docs_url=None if frozen_mode else "/docs",
        redoc_url=None if frozen_mode else "/redoc",
        openapi_url=None if frozen_mode else "/openapi.json",
    )

    @application.exception_handler(RequestValidationError)
    async def _sanitized_validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        # Never echo raw request payloads/secrets in 422 validation errors on /api/settings*
        if request.url.path.startswith("/api/settings"):
            sanitized_errors = []
            for err in exc.errors():
                clean_err = {
                    "type": err.get("type"),
                    "loc": err.get("loc"),
                    "msg": err.get("msg"),
                }
                sanitized_errors.append(clean_err)
            return JSONResponse(
                status_code=422,
                content={"detail": sanitized_errors},
            )
        return await request_validation_exception_handler(request, exc)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Genshin-Companion-Action"],
        expose_headers=["X-Artifact-Cleared-Through"],
    )
    application.add_middleware(LocalSecurityMiddleware)

    application.include_router(health_router)
    application.include_router(notes_router)
    application.include_router(planner_router)
    application.include_router(timers_router)
    application.include_router(artifacts_router)
    application.include_router(map_router)
    application.include_router(settings_backup_router)
    application.include_router(ws_router)

    # Serve built React frontend directly when frontend/dist exists (single-process App Mode)
    frontend_dist = get_frontend_dist_dir()
    if (frontend_dist / "index.html").is_file():
        application.mount(
            "/",
            StaticFiles(directory=str(frontend_dist), html=True),
            name="frontend",
        )

    return application


app = create_app()
