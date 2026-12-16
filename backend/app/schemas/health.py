from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    mock_mode: bool
    active_modules: list[str]


UpdateCheckStatus = Literal[
    "up_to_date",
    "update_available",
    "unconfigured",
    "offline_mock",
    "error",
]


class UpdateCheckResponse(BaseModel):
    current_version: str
    latest_version: str | None = None
    update_available: bool = False
    status: UpdateCheckStatus
    release_url: str | None = None
    download_url: str | None = None
    asset_name: str | None = None
    published_at: str | None = None
    checked_at: datetime
    repo: str = ""
    message: str | None = None
