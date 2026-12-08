from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.routers.ws import WebSocketHub
from app.schemas.notes import NotesResponse
from app.services.hoyolab import (
    HoyolabConfigError,
    HoyolabService,
    HoyolabUpstreamError,
)

router = APIRouter(prefix="/api", tags=["notes"])


@router.get("/notes", response_model=NotesResponse)
async def get_notes(
    request: Request,
    refresh: bool = Query(default=False),
) -> NotesResponse:
    hoyolab_service: HoyolabService = request.app.state.hoyolab_service
    ws_hub: WebSocketHub = request.app.state.ws_hub

    try:
        notes, did_refresh = await hoyolab_service.get_notes(refresh=refresh)
    except HoyolabConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except HoyolabUpstreamError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if refresh and did_refresh:
        await ws_hub.broadcast_notes(notes)

    return notes
