"""In-App Settings (session-only RAM default + browser cookie import) & 1-Click SQLite Backup/Restore."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, SecretStr, StrictInt, field_validator

from app.config import PROJECT_ROOT, Settings
from app.db import get_db
from app.services import backup as backup_service

router = APIRouter(prefix="/api", tags=["settings-backup"])

CookieStorageMode = Literal["none", "session", "env"]
BrowserChoice = Literal["auto", "edge", "chrome", "brave", "firefox"]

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
_HOYOLAB_COOKIE_MAP: dict[str, tuple[str, str]] = {
    "ltuid_v2": ("HOYOLAB_LTUID_V2", "HOYOLAB_LTUID_V2"),
    "ltoken_v2": ("HOYOLAB_LTOKEN_V2", "HOYOLAB_LTOKEN_V2"),
    "ltmid_v2": ("HOYOLAB_LTMID_V2", "HOYOLAB_LTMID_V2"),
    "ltuid": ("HOYOLAB_LTUID", "HOYOLAB_LTUID"),
    "ltoken": ("HOYOLAB_LTOKEN", "HOYOLAB_LTOKEN"),
}
_HOYOLAB_DOMAINS = ["hoyolab.com", ".hoyolab.com", "account.hoyolab.com"]


class AppSettingsResponse(BaseModel):
    mock_mode: bool
    server_region: str
    artifact_hotkey: str
    monitor_index: int
    genshin_uid: int | None
    has_hoyolab_cookies: bool
    cookie_storage: CookieStorageMode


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
    cookie_header: SecretStr | None = None
    persist_cookies: bool = False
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


class BrowserCookieImportRequest(BaseModel):
    browser: BrowserChoice = "auto"
    persist_cookies: bool = False


class BackupPayload(BaseModel):
    schema_version: StrictInt = Field(..., ge=1)
    exported_at: str | None = None
    tables: dict[str, list[dict[str, Any]]]


class BackupImportResponse(BaseModel):
    status: str
    restored_counts: dict[str, int]
    total_rows: int


def parse_hoyolab_cookie_header(raw_header: str) -> dict[str, str]:
    """Extract only recognized HoYoLAB auth cookies from a pasted Cookie header string."""
    extracted: dict[str, str] = {}
    for segment in raw_header.split(";"):
        if "=" not in segment:
            continue
        key, val = segment.split("=", 1)
        clean_key = key.strip()
        clean_val = val.strip().strip('"').strip("'")
        if clean_key in _HOYOLAB_COOKIE_MAP and clean_val:
            extracted[clean_key] = clean_val
    return extracted


def _read_hoyolab_browser_cookies(browser: BrowserChoice) -> dict[str, str]:
    """Passively read hoyolab.com auth cookies from the user's local browser profile."""
    try:
        import rookiepy  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "Browser cookie import requires 'rookiepy' in backend/.venv."
        ) from exc

    loaders: list[tuple[str, Any]] = []
    browser_funcs = {
        "edge": getattr(rookiepy, "edge", None),
        "chrome": getattr(rookiepy, "chrome", None),
        "brave": getattr(rookiepy, "brave", None),
        "firefox": getattr(rookiepy, "firefox", None),
    }

    if browser == "auto":
        order = ("edge", "chrome", "brave", "firefox")
    else:
        order = (browser,)

    for name in order:
        fn = browser_funcs.get(name)
        if callable(fn):
            loaders.append((name, fn))

    last_error: str | None = None
    for _, loader in loaders:
        try:
            raw_cookies = loader(domains=_HOYOLAB_DOMAINS)
        except Exception as exc:
            last_error = str(exc)
            continue
        found: dict[str, str] = {}
        for item in raw_cookies or ():
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            value = str(item.get("value", "")).strip()
            if name in _HOYOLAB_COOKIE_MAP and value:
                found[name] = value
        has_v2 = bool(found.get("ltuid_v2") and found.get("ltoken_v2"))
        has_legacy = bool(found.get("ltuid") and found.get("ltoken"))
        if has_v2 or has_legacy:
            return found

    if last_error:
        raise ValueError(
            "Could not read HoYoLAB cookies from your browser (it may be locked or not logged in). "
            "Make sure you are signed into hoyolab.com, or use 'Paste Cookie String' below."
        )
    raise ValueError(
        "No active HoYoLAB login cookies found in the selected browser. "
        "Sign into hoyolab.com in your browser first, then click Import again."
    )


def _resolve_cookie_storage(request: Request, settings: Settings) -> CookieStorageMode:
    if not settings.has_valid_cookie_pair():
        return "none"
    stored = getattr(request.app.state, "cookie_storage", None)
    if stored in ("session", "env"):
        return stored
    return "env"


def _to_settings_response(
    request: Request, settings: Settings
) -> AppSettingsResponse:
    return AppSettingsResponse(
        mock_mode=settings.MOCK_MODE,
        server_region=settings.SERVER_REGION,
        artifact_hotkey=settings.ARTIFACT_HOTKEY,
        monitor_index=settings.MONITOR_INDEX,
        genshin_uid=settings.GENSHIN_UID,
        has_hoyolab_cookies=settings.has_valid_cookie_pair(),
        cookie_storage=_resolve_cookie_storage(request, settings),
    )


def _format_env_value(val: str) -> str:
    cleaned = val.replace("\r", "").replace("\n", "")
    if any(ch in cleaned for ch in (" ", "#", '"', "'")):
        escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return cleaned


def _update_env_file(env_path: Path, updates: dict[str, str | None]) -> None:
    """Safely update specified KEY=VALUE pairs in .env, removing duplicate occurrences of updated/cleared keys."""
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    handled: set[str] = set()
    out_lines: list[str] = []

    for line in existing_lines:
        match = _ENV_LINE_RE.match(line)
        if match and match.group(1) in updates:
            key = match.group(1)
            if key not in handled:
                handled.add(key)
                new_val = updates[key]
                if new_val is not None:
                    out_lines.append(f"{key}={_format_env_value(new_val)}")
            # Subsequent duplicate occurrences of any updated/cleared key are always dropped
        else:
            out_lines.append(line)

    for key, new_val in updates.items():
        if key not in handled and new_val is not None:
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


def _apply_settings_update(
    request: Request,
    settings: Settings,
    *,
    env_updates: dict[str, str | None],
    model_updates: dict[str, Any],
    cookie_storage: CookieStorageMode | None = None,
    invalidate_credentials: bool = False,
) -> Settings:
    if env_updates:
        _update_env_file(_resolve_env_path(request), env_updates)
    if model_updates:
        updated_settings = settings.model_copy(update=model_updates)
        request.app.state.settings = updated_settings
        hoyolab_service = getattr(request.app.state, "hoyolab_service", None)
        if hoyolab_service is not None:
            if hasattr(hoyolab_service, "update_settings"):
                hoyolab_service.update_settings(
                    updated_settings,
                    clear_caches=invalidate_credentials,
                )
            elif hasattr(hoyolab_service, "_settings"):
                hoyolab_service._settings = updated_settings
        settings = updated_settings
    if cookie_storage is not None:
        request.app.state.cookie_storage = cookie_storage
    if invalidate_credentials:
        prev_gen = int(getattr(request.app.state, "settings_generation", 0))
        request.app.state.settings_generation = prev_gen + 1
    return settings


@router.get("/settings", response_model=AppSettingsResponse)
async def get_app_settings(request: Request) -> AppSettingsResponse:
    settings: Settings = request.app.state.settings
    return _to_settings_response(request, settings)


@router.put("/settings", response_model=AppSettingsResponse)
async def update_app_settings(
    payload: AppSettingsUpdate,
    request: Request,
) -> AppSettingsResponse:
    settings: Settings = request.app.state.settings
    env_updates: dict[str, str | None] = {}
    model_updates: dict[str, Any] = {}
    next_cookie_storage: CookieStorageMode | None = None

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
        next_cookie_storage = "none"
    else:
        incoming_cookies: dict[str, str] = {}
        if payload.cookie_header is not None:
            raw_hdr = payload.cookie_header.get_secret_value().strip()
            if raw_hdr:
                parsed = parse_hoyolab_cookie_header(raw_hdr)
                if not parsed:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="No HoYoLAB cookies (ltuid_v2 / ltoken_v2 / ltmid_v2) found in pasted string.",
                    )
                incoming_cookies.update(parsed)

        if payload.ltuid_v2 is not None and payload.ltuid_v2.get_secret_value().strip():
            incoming_cookies["ltuid_v2"] = payload.ltuid_v2.get_secret_value().strip()
        if payload.ltoken_v2 is not None and payload.ltoken_v2.get_secret_value().strip():
            incoming_cookies["ltoken_v2"] = payload.ltoken_v2.get_secret_value().strip()
        if payload.ltmid_v2 is not None and payload.ltmid_v2.get_secret_value().strip():
            incoming_cookies["ltmid_v2"] = payload.ltmid_v2.get_secret_value().strip()

        if incoming_cookies:
            for cookie_key, cookie_val in incoming_cookies.items():
                env_key, model_field = _HOYOLAB_COOKIE_MAP[cookie_key]
                model_updates[model_field] = SecretStr(cookie_val)
                if payload.persist_cookies:
                    env_updates[env_key] = cookie_val
            next_cookie_storage = "env" if payload.persist_cookies else "session"

    settings = _apply_settings_update(
        request,
        settings,
        env_updates=env_updates,
        model_updates=model_updates,
        cookie_storage=next_cookie_storage,
        invalidate_credentials=next_cookie_storage is not None,
    )
    return _to_settings_response(request, settings)


@router.post("/settings/import-browser-cookies", response_model=AppSettingsResponse)
async def import_browser_cookies(
    payload: BrowserCookieImportRequest,
    request: Request,
) -> AppSettingsResponse:
    """Passively import HoYoLAB cookies from the user's local browser (session-only by default)."""
    start_gen = int(getattr(request.app.state, "settings_generation", 0))
    try:
        extracted = await asyncio.to_thread(
            _read_hoyolab_browser_cookies, payload.browser
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    # If Disconnect or another credential update ran while the browser read was in flight,
    # discard this stale import result so it cannot undo Disconnect.
    current_gen = int(getattr(request.app.state, "settings_generation", 0))
    current_settings: Settings = request.app.state.settings
    if current_gen != start_gen:
        return _to_settings_response(request, current_settings)

    env_updates: dict[str, str | None] = {}
    model_updates: dict[str, Any] = {}
    for cookie_key, cookie_val in extracted.items():
        env_key, model_field = _HOYOLAB_COOKIE_MAP[cookie_key]
        model_updates[model_field] = SecretStr(cookie_val)
        if payload.persist_cookies:
            env_updates[env_key] = cookie_val

    settings = _apply_settings_update(
        request,
        current_settings,
        env_updates=env_updates,
        model_updates=model_updates,
        cookie_storage="env" if payload.persist_cookies else "session",
        invalidate_credentials=True,
    )
    return _to_settings_response(request, settings)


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
