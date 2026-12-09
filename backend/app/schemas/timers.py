from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

TimerCategory = Literal["local_specialty", "world_boss", "custom"]

DEFAULT_DURATIONS: dict[str, int] = {
    "local_specialty": 172800,  # 48 hours
    "world_boss": 180,          # 3 minutes
}


class TimerCreate(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    category: TimerCategory
    duration_seconds: int | None = Field(default=None, ge=1, le=604800)

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Timer label must not be blank.")
        return stripped

    @model_validator(mode="after")
    def _apply_category_defaults(self) -> TimerCreate:
        if self.duration_seconds is None:
            if self.category == "custom":
                raise ValueError("duration_seconds is required for custom timers.")
            self.duration_seconds = DEFAULT_DURATIONS[self.category]
        return self


class TimerResponse(BaseModel):
    id: int
    label: str
    category: TimerCategory
    duration_seconds: int
    started_at: datetime
    expires_at: datetime
    material_key: str | None = None
    harvested_count: int = Field(default=1, ge=1)


class TimerPreset(BaseModel):
    id: str
    label: str
    category: Literal["local_specialty", "world_boss"]
    duration_seconds: int
    region: str
