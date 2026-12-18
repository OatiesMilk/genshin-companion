from __future__ import annotations

import math
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.timers import TimerResponse

PinCategory = Literal[
    "waypoint",
    "oculus",
    "chest",
    "specialty",
    "boss",
    "domain",
    "custom",
]

TrackerMode = Literal["mock", "live"]

SubMapKey = Literal[
    "teyvat",
    "enkanomiya",
    "chasm_underground",
    "sea_of_bygone_eras",
    "ancient_sacred_mountain",
]

VALID_SUBMAP_KEYS: tuple[SubMapKey, ...] = (
    "teyvat",
    "enkanomiya",
    "chasm_underground",
    "sea_of_bygone_eras",
    "ancient_sacred_mountain",
)

WORLD_MIN = -4096.0
WORLD_MAX = 4096.0

_NON_NULLABLE_UPDATE_FIELDS = (
    "title",
    "category",
    "region",
    "x",
    "y",
    "notes",
    "collected",
)


def _ensure_finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("Coordinate must be a finite number.")
    return float(value)


class MapPinCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    category: PinCategory = "custom"
    region: str = Field(default="Teyvat", min_length=1, max_length=60)
    x: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    y: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    notes: str = Field(default="", max_length=500)
    collected: bool = False
    is_custom: bool = True
    route_order: int | None = Field(default=None, ge=1, le=999)

    @field_validator("title", "region")
    @classmethod
    def _strip_required_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank.")
        return stripped

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str) -> str:
        return value.strip()

    @field_validator("x", "y")
    @classmethod
    def _validate_finite_coord(cls, value: float) -> float:
        return _ensure_finite(value)


class MapPinUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    category: PinCategory | None = None
    region: str | None = Field(default=None, min_length=1, max_length=60)
    x: float | None = Field(default=None, ge=WORLD_MIN, le=WORLD_MAX)
    y: float | None = Field(default=None, ge=WORLD_MIN, le=WORLD_MAX)
    notes: str | None = Field(default=None, max_length=500)
    collected: bool | None = None
    route_order: int | None = Field(default=None, ge=1, le=999)

    @field_validator("title", "region")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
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

    @field_validator("x", "y")
    @classmethod
    def _validate_optional_finite_coord(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return _ensure_finite(value)

    @model_validator(mode="after")
    def _reject_explicit_nulls_on_non_nullable_fields(self) -> MapPinUpdate:
        for field_name in _NON_NULLABLE_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null.")
        return self


class MapPinResponse(BaseModel):
    id: int
    title: str
    category: PinCategory
    region: str
    x: float
    y: float
    notes: str
    collected: bool
    is_custom: bool
    route_order: int | None
    created_at: datetime
    updated_at: datetime


class PlayerPosition(BaseModel):
    x: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    y: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    angle: float = Field(ge=0.0, lt=360.0)
    confidence: float = Field(ge=0.0, le=1.0)
    region: str = "teyvat"
    stale: bool = False
    is_underground: bool = False
    active_floor_id: int | None = None
    active_floor_name: str | None = None

    @field_validator("x", "y", "confidence")
    @classmethod
    def _validate_finite_float(cls, value: float) -> float:
        return _ensure_finite(value)

    @field_validator("angle", mode="before")
    @classmethod
    def _normalize_angle(cls, value: float) -> float:
        num = _ensure_finite(float(value))
        norm = num % 360.0
        if norm >= 360.0 or norm < 0.0:
            norm = 0.0
        return norm


class TrackerStartRequest(BaseModel):
    region: str = Field(default="teyvat", min_length=1, max_length=60)

    @field_validator("region")
    @classmethod
    def _strip_region(cls, value: str) -> str:
        stripped = value.strip().lower()
        if not stripped:
            raise ValueError("region must not be blank.")
        if stripped not in VALID_SUBMAP_KEYS:
            raise ValueError(f"Unknown sub-map region '{value}'.")
        return stripped


class TrackerSwitchRequest(BaseModel):
    map_key: SubMapKey


class FloorLockRequest(BaseModel):
    floor_id: int | None = Field(strict=True)


class TrackerStatusResponse(BaseModel):
    paused_reason: str | None = None
    locked_floor_id: int | None = None
    running: bool
    mode: TrackerMode
    hz: float
    confidence_threshold: float
    monitor_index: int
    active_map_key: SubMapKey = "teyvat"
    is_underground: bool = False
    active_floor_id: int | None = None
    active_floor_name: str | None = None
    last_position: PlayerPosition | None = None
    fix_lost: bool = False
    last_error: str | None = None
    started_at: datetime | None = None


class SubMapInfo(BaseModel):
    map_key: SubMapKey
    map_id: int
    name: str
    short_label: str
    has_reference_map: bool
    has_hd_tiles: bool
    has_layers: bool
    has_underground_floors: bool
    reference_url: str | None = None
    tiles_url: str | None = None
    max_zoom: int = 5
    max_native_zoom: int = 6
    world_min: float = WORLD_MIN
    world_max: float = WORLD_MAX
    map_scale: float = 1.0 / 16.0


class MapConfigResponse(BaseModel):
    map_key: SubMapKey = "teyvat"
    name: str = "Teyvat"
    has_reference_map: bool
    reference_url: str | None = None
    tiles_url: str | None = None
    max_zoom: int = 5
    max_native_zoom: int = 6
    world_min: float = WORLD_MIN
    world_max: float = WORLD_MAX
    map_scale: float = 1.0 / 16.0
    underground_floors_count: int = 0


MaterialCategoryType = Literal["local_specialty", "world_boss"]


class MaterialSpawnNode(BaseModel):
    node_id: str
    material_key: str
    x: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    y: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    region: str
    description: str
    collected: bool
    collected_at: datetime | None = None
    respawn_at: datetime | None = None


class MaterialOverlayResponse(BaseModel):
    material_key: str
    material_name: str
    category: MaterialCategoryType
    respawn_seconds: int
    total_count: int = Field(ge=0)
    remaining_count: int = Field(ge=0)
    collected_count: int = Field(ge=0)
    active_timer: TimerResponse | None = None
    nodes: list[MaterialSpawnNode]


class MaterialNodeActionResponse(BaseModel):
    node: MaterialSpawnNode
    overlay: MaterialOverlayResponse
    timer: TimerResponse | None = None
    updated_build_ids: list[int]
    already_collected: bool = False


ExplorationLayerKey = Literal[
    "waypoints",
    "domains",
    "oculi",
    "shrines",
    "chests",
    "collectibles",
]


class ExplorationLayerSummary(BaseModel):
    layer_key: ExplorationLayerKey
    label: str
    total_count: int = Field(ge=0)
    collected_count: int = Field(ge=0)


class ExplorationLayerNode(BaseModel):
    node_id: str
    layer_key: ExplorationLayerKey
    subtype: str
    x: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    y: float = Field(ge=WORLD_MIN, le=WORLD_MAX)
    collected: bool = False


class ExplorationLayerResponse(BaseModel):
    layer_key: ExplorationLayerKey
    label: str
    total_count: int = Field(ge=0)
    collected_count: int = Field(ge=0)
    nodes: list[ExplorationLayerNode]


class ExplorationNodeToggleResponse(BaseModel):
    layer_key: ExplorationLayerKey
    node_id: str
    collected: bool
    collected_count: int = Field(ge=0)
    total_count: int = Field(ge=0)


class UndergroundFloorOverlay(BaseModel):
    floor_id: int
    group_id: int
    name: str
    short_name: str = ""
    region: str = "Teyvat"
    world_bounds: tuple[float, float, float, float]
    lat_lng_bounds: tuple[tuple[float, float], tuple[float, float]]
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    entrance_x: float | None = None
    entrance_y: float | None = None
    image_url: str
    has_local_image: bool = False


class UndergroundFloorsResponse(BaseModel):
    map_key: SubMapKey = "teyvat"
    total_count: int = Field(ge=0)
    cached_image_count: int = Field(ge=0)
    floors: list[UndergroundFloorOverlay]


MapAssetSyncState = Literal["idle", "checking", "syncing", "completed", "error"]


class MapAssetsStatusResponse(BaseModel):
    state: MapAssetSyncState = "idle"
    local_version: str | None = None
    latest_version: str | None = None
    update_available: bool = False
    progress_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    stage: str = ""
    last_checked_at: datetime | None = None
    last_synced_at: datetime | None = None
    error: str | None = None
