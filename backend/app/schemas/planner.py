from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

DayOfWeek = Literal[
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]

GoalType = Literal["character", "weapon"]


class DomainScheduleItem(BaseModel):
    id: str
    domain_name: str
    region: str
    category: Literal["talent", "weapon"]
    series_name: str
    materials: list[str]
    schedule_days: list[DayOfWeek]


class CatalogCharacter(BaseModel):
    name: str
    element: str
    region: str
    talent_series: str
    material_name: str
    domain_name: str
    open_days: list[DayOfWeek]


class CatalogWeapon(BaseModel):
    name: str
    weapon_type: str
    rarity: int
    material_series: str
    material_name: str
    domain_name: str
    open_days: list[DayOfWeek]


class PlannerCatalogResponse(BaseModel):
    characters: list[CatalogCharacter]
    weapons: list[CatalogWeapon]
    domains: list[DomainScheduleItem]


def _dedupe_days(days: list[DayOfWeek]) -> list[DayOfWeek]:
    seen: set[DayOfWeek] = set()
    result: list[DayOfWeek] = []
    for day in days:
        if day not in seen:
            seen.add(day)
            result.append(day)
    return result


class FarmingGoalCreate(BaseModel):
    goal_type: GoalType
    target_name: str = Field(min_length=1, max_length=120)
    material_name: str = Field(min_length=1, max_length=120)
    domain_name: str = Field(min_length=1, max_length=120)
    open_days: list[DayOfWeek] = Field(min_length=1)
    current_count: int = Field(default=0, ge=0)
    target_count: int = Field(default=1, ge=1)
    priority: int = Field(default=1, ge=1, le=5)
    notes: str = Field(default="", max_length=500)

    @field_validator("target_name", "material_name", "domain_name")
    @classmethod
    def _strip_required_str(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank.")
        return stripped

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str) -> str:
        return value.strip()

    @field_validator("open_days")
    @classmethod
    def _dedupe_open_days(cls, value: list[DayOfWeek]) -> list[DayOfWeek]:
        return _dedupe_days(value)


class FarmingGoalUpdate(BaseModel):
    target_name: str | None = Field(default=None, min_length=1, max_length=120)
    material_name: str | None = Field(default=None, min_length=1, max_length=120)
    domain_name: str | None = Field(default=None, min_length=1, max_length=120)
    open_days: list[DayOfWeek] | None = Field(default=None, min_length=1)
    current_count: int | None = Field(default=None, ge=0)
    target_count: int | None = Field(default=None, ge=1)
    completed: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=5)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("target_name", "material_name", "domain_name")
    @classmethod
    def _strip_optional_str(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank.")
        return stripped

    @field_validator("notes")
    @classmethod
    def _strip_optional_notes(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("open_days")
    @classmethod
    def _dedupe_optional_days(cls, value: list[DayOfWeek] | None) -> list[DayOfWeek] | None:
        if value is None:
            return None
        return _dedupe_days(value)


class FarmingGoalResponse(BaseModel):
    id: int
    goal_type: GoalType
    target_name: str
    material_name: str
    domain_name: str
    open_days: list[DayOfWeek]
    current_count: int
    target_count: int
    completed: bool
    priority: int
    notes: str
    created_at: datetime
    updated_at: datetime


class PlannerTodayResponse(BaseModel):
    server_timezone: Literal["UTC+8", "UTC+1", "UTC-5"] = "UTC+8"
    server_time: datetime
    server_day: DayOfWeek
    is_sunday_all_open: bool
    next_daily_reset_at: datetime
    next_weekly_reset_at: datetime
    daily_reset_in_seconds: int = Field(ge=0)
    weekly_reset_in_seconds: int = Field(ge=0)
    open_domains: list[DomainScheduleItem]
    active_goals: list[FarmingGoalResponse]
