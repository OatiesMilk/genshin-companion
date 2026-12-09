from __future__ import annotations

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.db import get_db
from app.schemas.planner import (
    AscensionCalculateRequest,
    AscensionCalculateResponse,
    BuildMaterialProgressUpdate,
    CharacterBuildCreate,
    CharacterBuildResponse,
    CharacterBuildUpdate,
    DayOfWeek,
    FarmingGoalCreate,
    FarmingGoalResponse,
    FarmingGoalUpdate,
    PlannerCatalogResponse,
    PlannerRosterResponse,
    PlannerTodayResponse,
    WeaponBuildCreate,
    WeaponBuildResponse,
    WeaponBuildUpdate,
    WeaponCalculateRequest,
    WeaponCalculateResponse,
    WeaponRosterResponse,
)
from app.services import planner as planner_service
from app.services.ascension import build_calculate_response, get_character_full_or_none
from app.services.hoyolab import HoyolabService
from app.services.schedule import compute_server_schedule, get_catalog, get_open_domains
from app.services.weapon_ascension import (
    build_weapon_calculate_response,
    get_weapon_full_or_none,
)

router = APIRouter(prefix="/api/planner", tags=["planner"])


def _get_server_day(request: Request) -> DayOfWeek:
    settings = request.app.state.settings
    return compute_server_schedule(server_region=settings.resolved_server_region).server_day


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


@router.get("/roster", response_model=PlannerRosterResponse)
async def get_planner_roster(
    request: Request,
    refresh: bool = Query(default=False),
) -> PlannerRosterResponse:
    service: HoyolabService = request.app.state.hoyolab_service
    return await service.get_roster(refresh=refresh)


@router.post("/calculate", response_model=AscensionCalculateResponse)
async def calculate_ascension(
    request: Request,
    payload: AscensionCalculateRequest,
) -> AscensionCalculateResponse:
    char = get_character_full_or_none(payload.character_key)
    if char is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Character '{payload.character_key}' not found.",
        )
    return build_calculate_response(
        char,
        server_day=_get_server_day(request),
        current_level=payload.current_level,
        current_ascended=payload.current_ascended,
        target_level=payload.target_level,
        normal_current=payload.normal_current,
        normal_target=payload.normal_target,
        skill_current=payload.skill_current,
        skill_target=payload.skill_target,
        burst_current=payload.burst_current,
        burst_target=payload.burst_target,
    )


@router.get("/builds", response_model=list[CharacterBuildResponse])
async def list_character_builds(
    request: Request,
    completed: bool | None = Query(default=None),
    db: aiosqlite.Connection = Depends(get_db),
) -> list[CharacterBuildResponse]:
    return await planner_service.list_builds(
        db,
        completed=completed,
        server_day=_get_server_day(request),
    )


@router.post(
    "/builds",
    response_model=CharacterBuildResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_character_build(
    request: Request,
    payload: CharacterBuildCreate,
    db: aiosqlite.Connection = Depends(get_db),
) -> CharacterBuildResponse:
    try:
        return await planner_service.create_build(
            db,
            payload,
            server_day=_get_server_day(request),
        )
    except planner_service.UnknownCharacterError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch("/builds/{build_id}", response_model=CharacterBuildResponse)
async def update_character_build(
    request: Request,
    build_id: int,
    payload: CharacterBuildUpdate,
    db: aiosqlite.Connection = Depends(get_db),
) -> CharacterBuildResponse:
    try:
        updated = await planner_service.update_build(
            db,
            build_id,
            payload,
            server_day=_get_server_day(request),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Character build not found.",
        )
    return updated


@router.patch(
    "/builds/{build_id}/materials/{material_key}",
    response_model=CharacterBuildResponse,
)
async def update_character_build_material(
    request: Request,
    build_id: int,
    material_key: str,
    payload: BuildMaterialProgressUpdate,
    db: aiosqlite.Connection = Depends(get_db),
) -> CharacterBuildResponse:
    try:
        updated = await planner_service.update_build_material_progress(
            db,
            build_id,
            material_key,
            payload.owned_count,
            server_day=_get_server_day(request),
        )
    except planner_service.UnknownBuildMaterialError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Character build not found.",
        )
    return updated


@router.delete("/builds/{build_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_character_build(
    build_id: int,
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    deleted = await planner_service.delete_build(db, build_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Character build not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/weapons/roster", response_model=WeaponRosterResponse)
async def get_planner_weapon_roster(
    request: Request,
    refresh: bool = Query(default=False),
) -> WeaponRosterResponse:
    service: HoyolabService = request.app.state.hoyolab_service
    return await service.get_weapon_roster(refresh=refresh)


@router.post("/weapons/calculate", response_model=WeaponCalculateResponse)
async def calculate_weapon_ascension(
    request: Request,
    payload: WeaponCalculateRequest,
) -> WeaponCalculateResponse:
    weapon = get_weapon_full_or_none(payload.weapon_key)
    if weapon is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Weapon '{payload.weapon_key}' not found.",
        )
    return build_weapon_calculate_response(
        weapon,
        server_day=_get_server_day(request),
        current_level=payload.current_level,
        current_ascended=payload.current_ascended,
        target_level=payload.target_level,
        target_ascended=payload.target_ascended,
    )


@router.get("/weapons/builds", response_model=list[WeaponBuildResponse])
async def list_weapon_builds(
    request: Request,
    completed: bool | None = Query(default=None),
    db: aiosqlite.Connection = Depends(get_db),
) -> list[WeaponBuildResponse]:
    return await planner_service.list_weapon_builds(
        db,
        completed=completed,
        server_day=_get_server_day(request),
    )


@router.post(
    "/weapons/builds",
    response_model=WeaponBuildResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_weapon_build(
    request: Request,
    payload: WeaponBuildCreate,
    db: aiosqlite.Connection = Depends(get_db),
) -> WeaponBuildResponse:
    try:
        return await planner_service.create_weapon_build(
            db,
            payload,
            server_day=_get_server_day(request),
        )
    except planner_service.UnknownWeaponError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch("/weapons/builds/{build_id}", response_model=WeaponBuildResponse)
async def update_weapon_build(
    request: Request,
    build_id: int,
    payload: WeaponBuildUpdate,
    db: aiosqlite.Connection = Depends(get_db),
) -> WeaponBuildResponse:
    try:
        updated = await planner_service.update_weapon_build(
            db,
            build_id,
            payload,
            server_day=_get_server_day(request),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Weapon build not found.",
        )
    return updated


@router.patch(
    "/weapons/builds/{build_id}/materials/{material_key}",
    response_model=WeaponBuildResponse,
)
async def update_weapon_build_material(
    request: Request,
    build_id: int,
    material_key: str,
    payload: BuildMaterialProgressUpdate,
    db: aiosqlite.Connection = Depends(get_db),
) -> WeaponBuildResponse:
    try:
        updated = await planner_service.update_weapon_build_material_progress(
            db,
            build_id,
            material_key,
            payload.owned_count,
            server_day=_get_server_day(request),
        )
    except planner_service.UnknownBuildMaterialError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Weapon build not found.",
        )
    return updated


@router.delete("/weapons/builds/{build_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_weapon_build(
    build_id: int,
    db: aiosqlite.Connection = Depends(get_db),
) -> Response:
    deleted = await planner_service.delete_weapon_build(db, build_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Weapon build not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
