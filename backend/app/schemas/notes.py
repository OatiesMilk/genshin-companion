from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ExpeditionInfo(BaseModel):
    character_name: str
    icon: str | None = None
    status: Literal["Ongoing", "Finished"]
    remaining_seconds: int = Field(ge=0)


class NotesResponse(BaseModel):
    current_resin: int = Field(ge=0)
    max_resin: int = Field(ge=1)
    resin_recovery_seconds: int = Field(ge=0)
    completed_commissions: int = Field(ge=0, le=4)
    max_commissions: int = Field(default=4, ge=1)
    claimed_commission_reward: bool
    realm_currency: int = Field(ge=0)
    max_realm_currency: int = Field(ge=0)
    parametric_transformer_ready: bool
    parametric_transformer_recovery_seconds: int = Field(ge=0)
    expeditions: list[ExpeditionInfo]
    fetched_at: datetime
    is_mock: bool
    stale: bool = False
