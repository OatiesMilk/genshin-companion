from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ArtifactSlot = Literal["flower", "plume", "sands", "goblet", "circlet"]
RollTier = Literal["low", "mid", "high", "max"]
ArtifactSourceMode = Literal["ocr", "mock", "fixture"]


class ArtifactSubstat(BaseModel):
    key: str
    label: str
    value: float
    is_percent: bool
    rv_percent: float
    estimated_rolls: int = Field(ge=1, le=6)
    roll_tier: RollTier


class CharacterBuildMatch(BaseModel):
    name: str
    element: str
    score: float = Field(ge=0.0, le=100.0)
    reasons: list[str] = Field(min_length=1, max_length=3)


class ArtifactScanRequest(BaseModel):
    image_base64: str | None = None
    fixture_name: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]+$")


class ArtifactScanResponse(BaseModel):
    id: int
    set: str
    set_key: str
    slot: ArtifactSlot
    slot_label: str
    rarity: int = Field(ge=1, le=5)
    level: int = Field(ge=0, le=20)
    main_stat: str
    main_stat_key: str
    main_stat_value: float
    main_stat_is_percent: bool
    substats: list[ArtifactSubstat] = Field(default_factory=list, max_length=4)
    cv: float
    rv_percent: float
    projected_min_cv: float
    projected_max_cv: float
    projected_avg_cv: float
    projected_min_rv: float
    projected_max_rv: float
    top_characters: list[CharacterBuildMatch] = Field(default_factory=list, max_length=3)
    source_mode: ArtifactSourceMode
    scanned_at: datetime


class ArtifactHistoryResponse(BaseModel):
    items: list[ArtifactScanResponse]
    total: int
    limit: int
    offset: int


class GoodSubstat(BaseModel):
    key: str
    value: float


class GoodArtifact(BaseModel):
    setKey: str
    slotKey: ArtifactSlot
    level: int = Field(ge=0, le=20)
    rarity: int = Field(ge=1, le=5)
    mainStatKey: str
    location: str = ""
    lock: bool = False
    substats: list[GoodSubstat]


class GoodExportResponse(BaseModel):
    format: Literal["GOOD"] = "GOOD"
    version: Literal[2] = 2
    source: Literal["Genshin Companion"] = "Genshin Companion"
    artifacts: list[GoodArtifact]


class ArtifactConfigInfo(BaseModel):
    hotkey: str
    hotkey_enabled: bool
    monitor_index: int
