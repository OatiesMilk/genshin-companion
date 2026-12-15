"""In-App Settings (write-only masked cookies) & 1-Click SQLite Backup/Restore endpoints."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, SecretStr, StrictInt, field_validator

from app.config import PROJECT_ROOT, Settings
from app.db import get_db
from app.services import backup as backup_service

router = APIRouter(prefix="/api", tags=["settings-backup"])

_ALLOWED_REGIONS = frozenset(
    {
        "",
        "asia",
        "os_asia",
        "na",
        "america",
        "os_usa",
        "eu",
        "europe",
        "os_euro",
        "sar",
        "tw",
        "hk",
        "mo",
        "os_cht",
    }
)
_HOTKEY_RE = re.compile(r"^(?:F[1-9]|F1[0-2])$")
_ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


class AppSettingsResponse(BaseModel):
    mock_mode: bool
    server_region: str
    artifact_hotkey: str
    monitor_index: int
    genshin_uid: int | None
    has_hoyolab_cookies: bool


class AppSettingsUpdate(BaseModel):
    mock_mode: bool | None = None
    server_region: str | None = None
    artifact_hotkey: str | None = None
    monitor_index: int | None = Field(default=None, ge=1, le=8)
    genshin_uid: int | None = Field(default=None, ge=1)
    clear_genshin_uid: bool = False
    # Strictly write-only secret fields (never echoed back or logged)
    ltuid_v2: SecretStr | None = None
    ltoken_v2: SecretStr | None = None
    ltmid_v2: SecretStr | None = None
    clear_hoyolab_cookies: bool = False

    @field_validator("server_region", mode="before")
    @classmethod
    def _validate_region(cls, v: Any) -> str | None:
        if v is None:
            return None
        cleaned = str(v).strip().lower()
        if cleaned not in _ALLOWED_REGIONS:
            raise ValueError(
                "Invalid server_region. Use asia, america, europe, sar, or empty."
            )
        return cleaned

    @field_validator("artifact_hotkey", mode="before")
    @classmethod
    def _validate_hotkey(cls, v: Any) -> str | None:
        if v is None:
            return None
        cleaned = str(v).strip().upper()
        if not _HOTKEY_RE.match(cleaned):
            raise ValueError("Artifact hotkey must be a function key (F1–F12).")
        return cleaned


class BackupPayload(BaseModel):
    schema_version: StrictInt = Field(..., ge=1)
    exported_at: str | None = None
    tables: dict[str, list[dict[str, Any]]]


class BackupImportResponse(BaseModel):
    status: str
    restored_counts: dict[str, int]
    total_rows: int


def _to_settings_response(settings: Settings) -> AppSettingsResponse:
    return AppSettingsResponse(
        mock_mode=settings.MOCK_MODE,
        server_region=settings.SERVER_REGION,
        artifact_hotkey=settings.ARTIFACT_HOTKEY,
        monitor_index=settings.MONITOR_INDEX,
        genshin_uid=settings.GENSHIN_UID,
        has_hoyolab_cookies=settings.has_valid_cookie_pair(),
    )


def _format_env_value(val: str) -> str:
    cleaned = val.replace("\r", "").replace("\n", "")
    if any(ch in cleaned for ch in (" ", "#", '"', "'")):
        escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return cleaned


def _update_env_file(env_path: Path, updates: dict[str, str | None]) -> None:
    """Safely update specified KEY=VALUE pairs in .env while preserving all unrelated lines."""
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    out_lines: list[str] = []

    for line in existing_lines:
        match = _ENV_LINE_RE.match(line)
        if match and match.group(1) in remaining:
            key = match.group(1)
            new_val = remaining.pop(key)
            if new_val is not None:
                out_lines.append(f"{key}={_format_env_value(new_val)}")
            # If new_val is None, omit/clear the key cleanly
        else:
            out_lines.append(line)

    for key, new_val in remaining.items():
        if new_val is not None:
            out_lines.append(f"{key}={_format_env_value(new_val)}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = env_path.with_suffix(env_path.suffix + ".tmp")
    tmp_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    tmp_path.replace(env_path)


def _resolve_env_path(request: Request) -> Path:
    override = getattr(request.app.state, "env_file_path", None)
    if override is not None:
        return Path(override)
    return PROJECT_ROOT / ".env"


@router.get("/settings", response_model=AppSettingsResponse)
async def get_app_settings(request: Request) -> AppSettingsResponse:
    settings: Settings = request.app.state.settings
    return _to_settings_response(settings)


@router.put("/settings", response_model=AppSettingsResponse)
async def update_app_settings(
    payload: AppSettingsUpdate,
    request: Request,
) -> AppSettingsResponse:
    settings: Settings = request.app.state.settings
    env_updates: dict[str, str | None] = {}
    model_updates: dict[str, Any] = {}

    if payload.mock_mode is not None:
        env_updates["MOCK_MODE"] = "true" if payload.mock_mode else "false"
        model_updates["MOCK_MODE"] = payload.mock_mode

    if payload.server_region is not None:
        env_updates["SERVER_REGION"] = payload.server_region
        model_updates["SERVER_REGION"] = payload.server_region

    if payload.artifact_hotkey is not None:
        env_updates["ARTIFACT_HOTKEY"] = payload.artifact_hotkey
        model_updates["ARTIFACT_HOTKEY"] = payload.artifact_hotkey

    if payload.monitor_index is not None:
        env_updates["MONITOR_INDEX"] = str(payload.monitor_index)
        model_updates["MONITOR_INDEX"] = payload.monitor_index

    if payload.clear_genshin_uid:
        env_updates["GENSHIN_UID"] = None
        model_updates["GENSHIN_UID"] = None
    elif payload.genshin_uid is not None:
        env_updates["GENSHIN_UID"] = str(payload.genshin_uid)
        model_updates["GENSHIN_UID"] = payload.genshin_uid

    if payload.clear_hoyolab_cookies:
        for env_key in (
            "HOYOLAB_LTUID",
            "HOYOLAB_LTOKEN",
            "HOYOLAB_LTUID_V2",
            "HOYOLAB_LTOKEN_V2",
            "HOYOLAB_LTMID_V2",
        ):
            env_updates[env_key] = None
            model_updates[env_key] = None
    else:
        if payload.ltuid_v2 is not None and payload.ltuid_v2.get_secret_value().strip():
            val = payload.ltuid_v2.get_secret_value().strip()
            env_updates["HOYOLAB_LTUID_V2"] = val
            model_updates["HOYOLAB_LTUID_V2"] = SecretStr(val)
        if payload.ltoken_v2 is not None and payload.ltoken_v2.get_secret_value().strip():
            val = payload.ltoken_v2.get_secret_value().strip()
            env_updates["HOYOLAB_LTOKEN_V2"] = val
            model_updates["HOYOLAB_LTOKEN_V2"] = SecretStr(val)
        if payload.ltmid_v2 is not None and payload.ltmid_v2.get_secret_value().strip():
            val = payload.ltmid_v2.get_secret_value().strip()
            env_updates["HOYOLAB_LTMID_V2"] = val
            model_updates["HOYOLAB_LTMID_V2"] = SecretStr(val)

    if env_updates:
        _update_env_file(_resolve_env_path(request), env_updates)
        updated_settings = settings.model_copy(update=model_updates)
        request.app.state.settings = updated_settings
        notes_service = getattr(request.app.state, "notes_service", None)
        if notes_service is not None and hasattr(notes_service, "settings"):
            notes_service.settings = updated_settings
        settings = updated_settings

    return _to_settings_response(settings)


@router.get("/backup/export")
async def export_backup(db: aiosqlite.Connection = Depends(get_db)) -> Response:
    data = await backup_service.export_user_backup(db)
    date_slug = datetime.now(UTC).strftime("%Y-%m-%d")
    body = json.dumps(data, indent=2, ensure_ascii=False)
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="genshin-companion-backup-{date_slug}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/backup/import", response_model=BackupImportResponse)
async def import_backup(
    payload: BackupPayload,
    db: aiosqlite.Connection = Depends(get_db),
) -> BackupImportResponse:
    try:
        counts = await backup_service.import_user_backup(
            db,
            schema_version=payload.schema_version,
            tables=payload.tables,
        )
    except backup_service.BackupValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return BackupImportResponse(
        status="restored",
        restored_counts=counts,
        total_rows=sum(counts.values()),
    )
