from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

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


MaterialTier = Literal["core", "extra"]
MaterialCategory = Literal[
    "local_specialty",
    "world_boss",
    "talent_book_t2",
    "talent_book_t3",
    "talent_book_t4",
    "weekly_boss",
    "crown",
    "gem_sliver",
    "gem_fragment",
    "gem_chunk",
    "gem_gemstone",
    "mob_t1",
    "mob_t2",
    "mob_t3",
    "mora",
    "exp_wit",
]


class MaterialRequirementItem(BaseModel):
    key: str
    name: str
    category: MaterialCategory
    tier: MaterialTier
    required: int = Field(ge=0)
    owned: int = Field(default=0, ge=0)
    map_material_key: str | None = None


RosterSource = Literal["mock", "hoyolab", "cache", "catalog_fallback"]


class RosterCharacter(BaseModel):
    key: str
    name: str
    element: str
    rarity: int = Field(ge=4, le=5)
    weapon_type: str
    region: str
    owned: bool
    current_level: int = Field(ge=1, le=90)
    talent_series: str
    talent_domain: str
    open_days: list[DayOfWeek]
    open_today: bool
    specialty_key: str
    specialty_name: str
    boss_drop_key: str | None = None
    boss_drop_name: str | None = None
    boss_key: str | None = None
    boss_name: str | None = None
    weekly_boss_key: str
    weekly_boss_name: str
    weekly_boss_domain: str
    gem_prefix: str
    talent_books: list[str]
    mob_drop_series: list[str]


class PlannerRosterResponse(BaseModel):
    characters: list[RosterCharacter]
    owned_count: int = Field(ge=0)
    total_count: int = Field(ge=0)
    is_mock: bool
    stale: bool = False
    roster_source: RosterSource
    fetched_at: datetime
    error: str | None = None


def min_target_level_for_talent(max_talent_level: int) -> tuple[int, int]:
    """Return (min_character_level, required_ascension_phase) for a target talent level."""
    if max_talent_level <= 1:
        return (1, 0)
    if max_talent_level == 2:
        return (40, 2)
    if max_talent_level <= 4:
        return (50, 3)
    if max_talent_level <= 6:
        return (60, 4)
    if max_talent_level <= 8:
        return (70, 5)
    return (80, 6)


def _validate_target_bounds(
    current_level: int,
    target_level: int,
    normal_current: int,
    normal_target: int,
    skill_current: int,
    skill_target: int,
    burst_current: int,
    burst_target: int,
) -> None:
    if target_level < current_level:
        raise ValueError("target_level must be >= current_level.")
    if normal_target < normal_current:
        raise ValueError("normal_target must be >= normal_current.")
    if skill_target < skill_current:
        raise ValueError("skill_target must be >= skill_current.")
    if burst_target < burst_current:
        raise ValueError("burst_target must be >= burst_current.")

    max_target_talent = max(normal_target, skill_target, burst_target)
    min_level, req_phase = min_target_level_for_talent(max_target_talent)
    if target_level < min_level:
        raise ValueError(
            f"Talent target {max_target_talent} requires target_level >= {min_level} "
            f"(Ascension Phase {req_phase})."
        )


class AscensionCalculateRequest(BaseModel):
    character_key: str = Field(min_length=1, max_length=80)
    current_level: int = Field(default=1, ge=1, le=90)
    current_ascended: bool = False
    target_level: int = Field(default=90, ge=1, le=90)
    normal_current: int = Field(default=1, ge=1, le=10)
    normal_target: int = Field(default=9, ge=1, le=10)
    skill_current: int = Field(default=1, ge=1, le=10)
    skill_target: int = Field(default=9, ge=1, le=10)
    burst_current: int = Field(default=1, ge=1, le=10)
    burst_target: int = Field(default=9, ge=1, le=10)

    @field_validator("character_key")
    @classmethod
    def _strip_character_key(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("character_key must not be blank.")
        return stripped

    @model_validator(mode="after")
    def _validate_ranges(self) -> AscensionCalculateRequest:
        _validate_target_bounds(
            self.current_level,
            self.target_level,
            self.normal_current,
            self.normal_target,
            self.skill_current,
            self.skill_target,
            self.burst_current,
            self.burst_target,
        )
        return self


class AscensionCalculateResponse(BaseModel):
    character_key: str
    character_name: str
    element: str
    rarity: int
    region: str
    talent_series: str
    talent_domain: str
    open_days: list[DayOfWeek]
    open_today: bool
    current_level: int
    current_ascended: bool
    target_level: int
    normal_current: int
    normal_target: int
    skill_current: int
    skill_target: int
    burst_current: int
    burst_target: int
    core_materials: list[MaterialRequirementItem]
    extra_materials: list[MaterialRequirementItem]
    estimated_resin: int = Field(ge=0)
    total_mora: int = Field(ge=0)
    total_exp: int = Field(ge=0)


class CharacterBuildCreate(BaseModel):
    character_key: str = Field(min_length=1, max_length=80)
    is_prefarm: bool = False
    current_level: int = Field(default=1, ge=1, le=90)
    current_ascended: bool = False
    target_level: int = Field(default=90, ge=1, le=90)
    normal_current: int = Field(default=1, ge=1, le=10)
    normal_target: int = Field(default=9, ge=1, le=10)
    skill_current: int = Field(default=1, ge=1, le=10)
    skill_target: int = Field(default=9, ge=1, le=10)
    burst_current: int = Field(default=1, ge=1, le=10)
    burst_target: int = Field(default=9, ge=1, le=10)
    progress: dict[str, int] = Field(default_factory=dict)

    @field_validator("character_key")
    @classmethod
    def _strip_character_key(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("character_key must not be blank.")
        return stripped

    @field_validator("progress")
    @classmethod
    def _validate_progress(cls, value: dict[str, int]) -> dict[str, int]:
        cleaned: dict[str, int] = {}
        for k, v in value.items():
            if not k or not k.strip():
                raise ValueError("Material key must not be blank.")
            if v < 0 or v > 99_999_999:
                raise ValueError("Material owned count must be between 0 and 99,999,999.")
            cleaned[k.strip()] = v
        return cleaned

    @model_validator(mode="after")
    def _validate_ranges(self) -> CharacterBuildCreate:
        _validate_target_bounds(
            self.current_level,
            self.target_level,
            self.normal_current,
            self.normal_target,
            self.skill_current,
            self.skill_target,
            self.burst_current,
            self.burst_target,
        )
        return self


_NON_NULLABLE_BUILD_UPDATE_FIELDS = (
    "is_prefarm",
    "current_level",
    "current_ascended",
    "target_level",
    "normal_current",
    "normal_target",
    "skill_current",
    "skill_target",
    "burst_current",
    "burst_target",
    "completed",
)


class CharacterBuildUpdate(BaseModel):
    is_prefarm: bool | None = None
    current_level: int | None = Field(default=None, ge=1, le=90)
    current_ascended: bool | None = None
    target_level: int | None = Field(default=None, ge=1, le=90)
    normal_current: int | None = Field(default=None, ge=1, le=10)
    normal_target: int | None = Field(default=None, ge=1, le=10)
    skill_current: int | None = Field(default=None, ge=1, le=10)
    skill_target: int | None = Field(default=None, ge=1, le=10)
    burst_current: int | None = Field(default=None, ge=1, le=10)
    burst_target: int | None = Field(default=None, ge=1, le=10)
    completed: bool | None = None

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> CharacterBuildUpdate:
        for field_name in _NON_NULLABLE_BUILD_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null.")
        return self


class BuildMaterialProgressUpdate(BaseModel):
    owned_count: int = Field(ge=0, le=99_999_999)


class CharacterBuildResponse(BaseModel):
    id: int
    character_key: str
    character_name: str
    element: str
    rarity: int
    region: str
    is_prefarm: bool
    current_level: int
    current_ascended: bool
    target_level: int
    normal_current: int
    normal_target: int
    skill_current: int
    skill_target: int
    burst_current: int
    burst_target: int
    talent_series: str
    talent_domain: str
    open_days: list[DayOfWeek]
    open_today: bool
    core_materials: list[MaterialRequirementItem]
    extra_materials: list[MaterialRequirementItem]
    estimated_resin: int = Field(ge=0)
    completed: bool
    created_at: datetime
    updated_at: datetime
