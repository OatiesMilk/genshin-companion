from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.db import get_db
from app.schemas.timers import TimerCreate, TimerPreset, TimerResponse
from app.services import timers as timers_service

router = APIRouter(prefix="/api/timers", tags=["timers"])


@router.get("", response_model=list[TimerResponse])
async def list_timers(
    db: aiosqlite.Connection = Depends(get_db),
) -> list[TimerResponse]:
    return await timers_service.list_timers(db)


@router.get("/presets", response_model=list[TimerPreset])
async def get_timer_presets() -> list[TimerPreset]:
    return timers_service.load_timer_presets()


@router.post(
    "",
    response_model=TimerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_timer(
    payload: TimerCreate,
    db: aiosqlite.Connection = Depends(get_db),
) -> TimerResponse:
    return await timers_service.create_timer(db, payload)


@router.delete("/{timer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_timer(
    timer_id: int,
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    deleted = await timers_service.delete_timer(db, timer_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Timer not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
