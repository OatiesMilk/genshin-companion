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
InstallMode = Literal["installed", "portable", "dev"]
UpdateInstallState = Literal[
    "idle",
    "downloading",
    "verifying",
    "ready",
    "installing",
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
    can_auto_update: bool = False
    install_mode: InstallMode = "dev"
    server_instance_id: str = ""
    checksum_available: bool = False


class UpdateInstallStatusResponse(BaseModel):
    state: UpdateInstallState = "idle"
    target_version: str | None = None
    asset_name: str | None = None
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    progress_percent: float | None = None
    message: str | None = None
    can_auto_update: bool = False
    install_mode: InstallMode = "dev"
    server_instance_id: str = ""
