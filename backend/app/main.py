from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.db import Database
from app.routers import (
    WebSocketHub,
    health_router,
    notes_router,
    planner_router,
    timers_router,
    ws_router,
)
from app.services.hoyolab import HoyolabService


def create_app(
    settings: Settings | None = None,
    *,
    hoyolab_service: HoyolabService | None = None,
    ws_interval_seconds: float = 60.0,
) -> FastAPI:
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        db = Database(resolved_settings.resolved_database_path)
        await db.connect()

        ws_hub = WebSocketHub()
        notes_service = hoyolab_service or HoyolabService(resolved_settings)

        application.state.settings = resolved_settings
        application.state.db = db
        application.state.ws_hub = ws_hub
        application.state.hoyolab_service = notes_service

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
            ws_task.cancel()
            with suppress(asyncio.CancelledError):
                await ws_task
            await db.close()

    application = FastAPI(
        title="Genshin Companion API",
        version="0.1.0",
        description="Passive, read-only dual-monitor companion backend (Milestone 1).",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(notes_router)
    application.include_router(planner_router)
    application.include_router(timers_router)
    application.include_router(ws_router)

    return application


app = create_app()
