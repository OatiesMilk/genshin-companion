from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.db import get_db
from app.schemas.planner import (
    FarmingGoalCreate,
    FarmingGoalResponse,
    FarmingGoalUpdate,
    PlannerCatalogResponse,
    PlannerTodayResponse,
)
from app.services import planner as planner_service
from app.services.schedule import compute_server_schedule, get_catalog, get_open_domains

router = APIRouter(prefix="/api/planner", tags=["planner"])


@router.get("/today", response_model=PlannerTodayResponse)
async def get_planner_today(
    request: Request,
    db: aiosqlite.Connection = Depends(get_db),
) -> PlannerTodayResponse:
    settings = request.app.state.settings
    schedule = compute_server_schedule(server_region=settings.resolved_server_region)
    open_domains = get_open_domains(schedule.server_day)
    active_goals = await planner_service.list_goals(db, completed=False)
    return PlannerTodayResponse(
        server_timezone=schedule.server_timezone,
        server_time=schedule.server_time,
        server_day=schedule.server_day,
        is_sunday_all_open=schedule.is_sunday_all_open,
        next_daily_reset_at=schedule.next_daily_reset_at,
        next_weekly_reset_at=schedule.next_weekly_reset_at,
        daily_reset_in_seconds=schedule.daily_reset_in_seconds,
        weekly_reset_in_seconds=schedule.weekly_reset_in_seconds,
        open_domains=open_domains,
        active_goals=active_goals,
    )


@router.get("/catalog", response_model=PlannerCatalogResponse)
async def get_planner_catalog() -> PlannerCatalogResponse:
    return get_catalog()


@router.get("/goals", response_model=list[FarmingGoalResponse])
async def list_farming_goals(
    completed: bool | None = Query(default=None),
    db: aiosqlite.Connection = Depends(get_db),
) -> list[FarmingGoalResponse]:
    return await planner_service.list_goals(db, completed=completed)


@router.post(
    "/goals",
    response_model=FarmingGoalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_farming_goal(
    payload: FarmingGoalCreate,
    db: aiosqlite.Connection = Depends(get_db),
) -> FarmingGoalResponse:
    return await planner_service.create_goal(db, payload)


@router.patch("/goals/{goal_id}", response_model=FarmingGoalResponse)
async def update_farming_goal(
    goal_id: int,
    payload: FarmingGoalUpdate,
    db: aiosqlite.Connection = Depends(get_db),
) -> FarmingGoalResponse:
    updated = await planner_service.update_goal(db, goal_id, payload)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Farming goal not found.",
        )
    return updated


@router.delete("/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_farming_goal(
    goal_id: int,
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    deleted = await planner_service.delete_goal(db, goal_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Farming goal not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
