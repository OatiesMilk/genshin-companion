"""In-App Settings (session-only RAM default + browser cookie import)
& 1-Click SQLite Backup/Restore."""

from __future__ import annotations

import asyncio
import configparser
import contextlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import (
    UUID4,
    BaseModel,
    Field,
    SecretStr,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
)

from app.config import HdrMode, Settings
from app.db import get_db
from app.dpapi import protect_secret
from app.paths import _atomic_write_text, get_browser_import_temp_dir, get_env_file_path
from app.security import require_local_action
from app.services import backup as backup_service
from app.services import hoyolab_signin
from app.services.overlay import clamp_opacity

router = APIRouter(prefix="/api", tags=["settings-backup"])

_ENV_WRITE_LOCK = threading.Lock()

MAX_BACKUP_IMPORT_BYTES = 10 * 1024 * 1024  # 10 MB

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
_HOYOLAB_ENV_KEYS: tuple[str, ...] = tuple(
    env_key for env_key, _ in _HOYOLAB_COOKIE_MAP.values()
)
_HOYOLAB_DOMAINS = ["hoyolab.com", ".hoyolab.com", "account.hoyolab.com"]


class AppSettingsResponse(BaseModel):
    mock_mode: bool
    server_region: str
    artifact_hotkey: str
    monitor_index: int
    hdr_mode: HdrMode
    overlay_enabled: bool
    overlay_available: bool
    overlay_hotkey: str
    overlay_opacity: int
    overlay_error: str | None
    genshin_uid: int | None
    has_hoyolab_cookies: bool
    cookie_storage: CookieStorageMode


class AppSettingsUpdate(BaseModel):
    mock_mode: bool | None = None
    server_region: str | None = None
    artifact_hotkey: str | None = None
    overlay_enabled: bool | None = None
    overlay_hotkey: str | None = Field(default=None, pattern=r"^F(?:[1-9]|1[01])$")
    overlay_opacity: StrictInt | None = None
    hdr_mode: HdrMode | None = None
    monitor_index: int | None = Field(default=None, ge=1, le=8)
    genshin_uid: int | None = Field(default=None, ge=1)
    clear_genshin_uid: bool = False
    # Strictly write-only secret fields (never echoed back or logged)
    ltuid: SecretStr | None = None
    ltoken: SecretStr | None = None
    ltuid_v2: SecretStr | None = None
    ltoken_v2: SecretStr | None = None
    ltmid_v2: SecretStr | None = None
    cookie_header: SecretStr | None = None
    persist_cookies: bool | None = None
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


class SignInRequest(BaseModel, extra="forbid"):
    persist_cookies: StrictBool = False


class BrowserCookieImportRequest(SignInRequest):
    browser: BrowserChoice = "auto"


@dataclass
class _PendingSignIn:
    attempt_id: UUID4 | None
    cancelled: bool = False
    finished: asyncio.Event = field(default_factory=asyncio.Event)


class BackupPayload(BaseModel):
    schema_version: StrictInt = Field(..., ge=1)
    exported_at: str | None = None
    tables: dict[str, list[dict[str, Any]]]


class BackupImportResponse(BaseModel):
    status: str
    restored_counts: dict[str, int]
    total_rows: int


def _incomplete_session() -> HTTPException:
    return HTTPException(
        status_code=422,
        detail="Incomplete HoYoLAB sign-in info. Copy the whole Cookie value again.",
    )


def _valid_cookie_value(name: str, value: str) -> bool:
    if name in ("ltuid", "ltuid_v2"):
        return re.fullmatch(r"[0-9]{6,}", value) is not None
    if name in ("ltoken", "ltoken_v2"):
        return re.fullmatch(r"[^\s;]{16,}", value) is not None
    return True


def _validate_manual_cookie(name: str, value: str) -> None:
    if not _valid_cookie_value(name, value):
        raise _incomplete_session()


def parse_hoyolab_cookie_header(raw_header: str) -> dict[str, str]:
    """Extract only recognized HoYoLAB auth cookies from a pasted Cookie header string."""
    raw_header = re.sub(r"^cookie:\s*", "", raw_header.strip(), flags=re.IGNORECASE)
    if "\r" in raw_header or "\n" in raw_header:
        raise _incomplete_session()
    extracted: dict[str, str] = {}
    for segment in raw_header.split(";"):
        if "=" not in segment:
            continue
        key, val = segment.split("=", 1)
        clean_key = key.strip()
        if clean_key not in _HOYOLAB_COOKIE_MAP:
            continue
        clean_val = val.strip().strip("\"'").strip()
        _validate_manual_cookie(clean_key, clean_val)
        if clean_val:
            extracted[clean_key] = clean_val
    if not _has_valid_cookie_pair(extracted):
        raise _incomplete_session()
    return extracted


def _manual_cookie_updates(payload: AppSettingsUpdate) -> dict[str, str]:
    cookies = (
        parse_hoyolab_cookie_header(payload.cookie_header.get_secret_value())
        if payload.cookie_header is not None
        else {}
    )
    for name in _HOYOLAB_COOKIE_MAP:
        secret = getattr(payload, name)
        if secret is not None:
            value = secret.get_secret_value().strip()
            _validate_manual_cookie(name, value)
            if value:
                cookies[name] = value
    return cookies


def _is_cookie_expired(raw_expiry: Any, now: float) -> bool:
    """Return True if raw_expiry represents a past timestamp (seconds or ms)."""
    if isinstance(raw_expiry, bool) or not isinstance(raw_expiry, (int, float)):
        return False
    if raw_expiry <= 0:
        return False
    exp_sec = raw_expiry / 1000.0 if raw_expiry > 1e11 else float(raw_expiry)
    return exp_sec < now


def _extract_hoyolab_cookies(raw_cookies: Any) -> dict[str, str]:
    """Extract non-expired HoYoLAB auth cookies from rookiepy/SQLite cookie dicts."""
    now = time.time()
    found: dict[str, str] = {}
    for item in raw_cookies or ():
        if not isinstance(item, dict):
            continue
        raw_expiry = item.get("expires")
        if raw_expiry is None:
            raw_expiry = item.get("expiry")
        if _is_cookie_expired(raw_expiry, now):
            continue
        name = str(item.get("name", "")).strip()
        value = str(item.get("value", "")).strip()
        if name in _HOYOLAB_COOKIE_MAP and value and name not in found:
            found[name] = value
    return found


def _extract_firefox_container_cookies(raw_cookies: Any) -> dict[str, str]:
    """Extract HoYoLAB auth cookies from a single verified Firefox container."""
    now = time.time()
    containers: dict[str, dict[str, str]] = {}
    for item in raw_cookies or ():
        if not isinstance(item, dict):
            continue
        if "originAttributes" in item:
            container_key = item["originAttributes"]
        elif "origin_attributes" in item:
            container_key = item["origin_attributes"]
        else:
            continue
        if not isinstance(container_key, str):
            continue

        raw_expiry = item.get("expires")
        if raw_expiry is None:
            raw_expiry = item.get("expiry")
        if _is_cookie_expired(raw_expiry, now):
            continue

        name = str(item.get("name", "")).strip()
        value = str(item.get("value", "")).strip()
        if name not in _HOYOLAB_COOKIE_MAP or not value:
            continue

        bucket = containers.setdefault(container_key, {})
        if name not in bucket:
            bucket[name] = value

    for container_key in sorted(
        containers.keys(), key=lambda k: 0 if k == "" else 1
    ):
        bucket = containers[container_key]
        if _has_valid_cookie_pair(bucket):
            return bucket
    return {}


def _has_valid_cookie_pair(found: dict[str, str]) -> bool:
    has_v2 = bool(found.get("ltuid_v2") and found.get("ltoken_v2"))
    has_legacy = bool(found.get("ltuid") and found.get("ltoken"))
    return (has_v2 or has_legacy) and all(
        _valid_cookie_value(name, value) for name, value in found.items()
    )


def _get_default_firefox_roots() -> list[Path]:
    """Return existing Firefox profile root directories for the current OS."""
    candidates: list[Path] = []
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "Mozilla" / "Firefox")
        localappdata = os.environ.get("LOCALAPPDATA")
        if localappdata:
            candidates.append(Path(localappdata) / "Mozilla" / "Firefox")
    elif sys.platform == "darwin":
        candidates.append(
            Path.home() / "Library" / "Application Support" / "Firefox"
        )
    else:
        candidates.append(Path.home() / ".mozilla" / "firefox")

    roots: list[Path] = []
    seen: set[Path] = set()
    for cand in candidates:
        try:
            if not cand.is_dir():
                continue
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved not in seen:
            seen.add(resolved)
            roots.append(resolved)
    return roots


def _firefox_db_activity_mtime(db_path: Path) -> float | None:
    try:
        mtime = db_path.stat().st_mtime
    except OSError:
        return None
    wal_path = db_path.with_name(db_path.name + "-wal")
    with contextlib.suppress(OSError):
        mtime = max(mtime, wal_path.stat().st_mtime)
    return mtime


def _discover_firefox_cookie_dbs(
    firefox_roots: list[Path] | None = None,
) -> list[Path]:
    """Discover all Firefox cookies.sqlite files, sorted most-recently-active first."""
    roots = _get_default_firefox_roots() if firefox_roots is None else firefox_roots
    candidates: list[Path] = []

    for root in roots:
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue

        for ini_name in ("profiles.ini", "installs.ini"):
            ini_path = root / ini_name
            parser = configparser.RawConfigParser(strict=False)
            parser.optionxform = str  # preserve case
            try:
                if not ini_path.is_file():
                    continue
                parser.read(ini_path, encoding="utf-8")
            except (configparser.Error, OSError, UnicodeError):
                continue
            for section in parser.sections():
                raw_path = parser.get(section, "Path", fallback=None)
                if raw_path:
                    is_rel = parser.get(section, "IsRelative", fallback="1").strip()
                    profile_dir = (
                        root / raw_path if is_rel != "0" else Path(raw_path)
                    )
                    candidates.append(profile_dir / "cookies.sqlite")
                raw_default = parser.get(section, "Default", fallback=None)
                if raw_default:
                    default_val = raw_default.strip()
                    if default_val not in ("0", "1"):
                        default_path = Path(default_val)
                        profile_dir = (
                            default_path
                            if default_path.is_absolute()
                            else root / default_path
                        )
                        candidates.append(profile_dir / "cookies.sqlite")

        for pattern in ("Profiles/*/cookies.sqlite", "*/cookies.sqlite"):
            try:
                candidates.extend(root.glob(pattern))
            except OSError:
                continue

    dated_dbs: list[tuple[float, Path]] = []
    seen: set[Path] = set()
    for cand in candidates:
        try:
            if not cand.is_file():
                continue
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        mtime = _firefox_db_activity_mtime(resolved)
        if mtime is not None:
            dated_dbs.append((mtime, resolved))

    dated_dbs.sort(key=lambda item: item[0], reverse=True)
    return [path for _, path in dated_dbs]


def _query_firefox_moz_cookies(con: sqlite3.Connection) -> list[tuple[Any, ...]]:
    cur = con.cursor()
    col_names = {
        str(col[1]).lower()
        for col in cur.execute("PRAGMA table_info(moz_cookies)").fetchall()
    }
    required_cols = {"host", "name", "value", "expiry", "originattributes"}
    if not required_cols.issubset(col_names):
        return []

    order_clause = (
        "CASE WHEN originAttributes = '' THEN 0 ELSE 1 END ASC, "
        "lastAccessed DESC, expiry DESC"
        if "lastaccessed" in col_names
        else "CASE WHEN originAttributes = '' THEN 0 ELSE 1 END ASC, expiry DESC"
    )
    return cur.execute(
        f"""
        SELECT host, name, value, expiry, originAttributes
        FROM moz_cookies
        WHERE lower(host) = 'hoyolab.com'
           OR lower(host) = '.hoyolab.com'
           OR lower(host) LIKE '%.hoyolab.com'
        ORDER BY {order_clause}
        """
    ).fetchall()


def _read_firefox_sqlite_copy(db_path: Path) -> list[dict[str, Any]]:
    """Read HoYoLAB cookies from Firefox cookies.sqlite (read-only first, temp copy fallback)."""
    rows: list[tuple[Any, ...]] = []
    read_direct = False
    try:
        ro_uri = f"{db_path.resolve().as_uri()}?mode=ro"
        con = sqlite3.connect(ro_uri, uri=True, timeout=1.0)
        try:
            rows = _query_firefox_moz_cookies(con)
            read_direct = True
        finally:
            con.close()
    except sqlite3.OperationalError:
        read_direct = False

    if not read_direct:
        stage_dir = get_browser_import_temp_dir()
        stage_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=stage_dir) as tmp_dir:
            tmp_root = Path(tmp_dir)
            dst = tmp_root / "cookies.sqlite"
            shutil.copy2(db_path, dst)
            for suffix in ("-wal", "-shm"):
                sidecar = db_path.with_name(db_path.name + suffix)
                with contextlib.suppress(FileNotFoundError):
                    shutil.copy2(sidecar, tmp_root / f"cookies.sqlite{suffix}")

            con = sqlite3.connect(str(dst))
            try:
                rows = _query_firefox_moz_cookies(con)
            finally:
                con.close()

    now = time.time()
    containers: dict[str, list[dict[str, Any]]] = {}
    for host, name, value, expiry, origin_attrs in rows:
        if not isinstance(origin_attrs, str):
            continue
        container_key = origin_attrs
        name_str = str(name or "").strip()
        value_str = str(value or "").strip()
        if (
            name_str not in _HOYOLAB_COOKIE_MAP
            or not value_str
            or _is_cookie_expired(expiry, now)
        ):
            continue
        bucket = containers.setdefault(container_key, [])
        if not any(item["name"] == name_str for item in bucket):
            bucket.append(
                {
                    "domain": str(host or ""),
                    "name": name_str,
                    "value": value_str,
                    "expires": expiry,
                    "originAttributes": container_key,
                }
            )

    for container_key in sorted(
        containers.keys(), key=lambda k: 0 if k == "" else 1
    ):
        bucket = containers[container_key]
        extracted = _extract_firefox_container_cookies(bucket)
        if _has_valid_cookie_pair(extracted):
            return bucket
    return []


def _read_firefox_hoyolab_cookies(
    rookiepy_mod: Any,
    *,
    firefox_roots: list[Path] | None = None,
) -> tuple[dict[str, str], str | None, bool]:
    """Read HoYoLAB cookies across all Firefox profiles.

    Returns (found_cookies, last_error, read_any_profile).
    """
    last_error: str | None = None
    try:
        cookie_dbs = _discover_firefox_cookie_dbs(firefox_roots)
    except (OSError, UnicodeError, configparser.Error) as exc:
        cookie_dbs = []
        last_error = str(exc)

    firefox_based_fn = getattr(rookiepy_mod, "firefox_based", None)
    firefox_fn = getattr(rookiepy_mod, "firefox", None)
    read_any_profile = False

    for db_path in cookie_dbs:
        try:
            raw_sqlite_cookies = _read_firefox_sqlite_copy(db_path)
            read_any_profile = True
            found = _extract_firefox_container_cookies(raw_sqlite_cookies)
            if _has_valid_cookie_pair(found):
                return found, None, True
        except Exception as exc:
            last_error = str(exc)

        if callable(firefox_based_fn):
            try:
                raw_cookies = firefox_based_fn(str(db_path), domains=_HOYOLAB_DOMAINS)
                read_any_profile = True
                found = _extract_firefox_container_cookies(raw_cookies)
                if _has_valid_cookie_pair(found):
                    return found, None, True
            except Exception as exc:
                last_error = str(exc)

    if not cookie_dbs and callable(firefox_fn):
        try:
            raw_cookies = firefox_fn(domains=_HOYOLAB_DOMAINS)
            read_any_profile = True
            found = _extract_firefox_container_cookies(raw_cookies)
            if _has_valid_cookie_pair(found):
                return found, None, True
        except Exception as exc:
            last_error = str(exc)

    return {}, last_error, read_any_profile


def _read_hoyolab_browser_cookies(browser: BrowserChoice) -> dict[str, str]:
    """Passively read hoyolab.com auth cookies from the user's local browser profile."""
    try:
        import rookiepy  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "Browser cookie import requires 'rookiepy' in backend/.venv."
        ) from exc

    browser_funcs = {
        "edge": getattr(rookiepy, "edge", None),
        "chrome": getattr(rookiepy, "chrome", None),
        "brave": getattr(rookiepy, "brave", None),
        "firefox": getattr(rookiepy, "firefox", None),
    }

    if browser == "auto":
        # Check Firefox before Chromium browsers (Edge/Chrome v130+ use App-Bound Encryption).
        order: tuple[BrowserChoice, ...] = ("firefox", "edge", "chrome", "brave")
    else:
        order = (browser,)

    had_readable_browser = False
    had_appbound_error = False
    had_other_error = False

    for name in order:
        if name == "firefox":
            found, ff_error, read_any = _read_firefox_hoyolab_cookies(rookiepy)
            if read_any:
                had_readable_browser = True
            if _has_valid_cookie_pair(found):
                return found
            if ff_error:
                had_other_error = True
            continue

        fn = browser_funcs.get(name)
        if not callable(fn):
            continue
        try:
            raw_cookies = fn(domains=_HOYOLAB_DOMAINS)
            had_readable_browser = True
        except Exception as exc:
            err_lower = str(exc).lower()
            if "appbound" in err_lower or "v130" in err_lower:
                had_appbound_error = True
            elif browser != "auto" or (
                "can't find" not in err_lower
                and "cannot find" not in err_lower
                and "no such file" not in err_lower
            ):
                had_other_error = True
            continue

        found = _extract_hoyolab_cookies(raw_cookies)
        if _has_valid_cookie_pair(found):
            return found

    if had_appbound_error and (
        browser in ("edge", "chrome", "brave") or not had_readable_browser
    ):
        raise ValueError(
            "Chrome/Edge v130+ uses Windows App-Bound Encryption, which blocks standard "
            "cookie import. Try selecting Firefox if you are logged in there, or use "
            "'Manual cookie paste' below."
        )
    if had_other_error and not had_readable_browser:
        raise ValueError(
            "Could not read HoYoLAB cookies from your browser (it may be locked or not logged in). "
            "Make sure you are signed into hoyolab.com, or use 'Manual cookie paste' below."
        )
    raise ValueError(
        "No active HoYoLAB login cookies found in the selected browser. "
        "Sign into hoyolab.com in your browser first, then click Import again "
        "(or use 'Manual cookie paste' below)."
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
        hdr_mode=settings.HDR_MODE,
        overlay_available=request.app.state.overlay.window is not None,
        overlay_enabled=settings.OVERLAY_ENABLED,
        overlay_hotkey=settings.OVERLAY_HOTKEY,
        overlay_opacity=settings.OVERLAY_OPACITY,
        overlay_error=request.app.state.overlay.error,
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
    """Safely update specified KEY=VALUE pairs in .env (case-insensitively),
    removing duplicate and case-variant occurrences of updated/cleared keys.
    """
    updates_by_upper: dict[str, tuple[str, str | None]] = {
        key.upper(): (key, val) for key, val in updates.items()
    }
    with _ENV_WRITE_LOCK:
        existing_lines: list[str] = []
        if env_path.is_file():
            existing_lines = env_path.read_text(encoding="utf-8").splitlines()

        handled: set[str] = set()
        out_lines: list[str] = []

        for line in existing_lines:
            match = _ENV_LINE_RE.match(line)
            key_upper = match.group(1).upper() if match else ""
            if match and key_upper in updates_by_upper:
                canonical_key, new_val = updates_by_upper[key_upper]
                if key_upper not in handled:
                    handled.add(key_upper)
                    if new_val is not None:
                        out_lines.append(f"{canonical_key}={_format_env_value(new_val)}")
                # Subsequent duplicate or case-variant occurrences are always dropped
            else:
                out_lines.append(line)

        for key_upper, (canonical_key, new_val) in updates_by_upper.items():
            if key_upper not in handled and new_val is not None:
                out_lines.append(f"{canonical_key}={_format_env_value(new_val)}")

        _atomic_write_text(env_path, "\n".join(out_lines) + "\n")


def _build_persisted_cookie_env_updates(
    settings: Settings,
    model_updates: dict[str, Any],
) -> dict[str, str | None]:
    """Return DPAPI-encrypted env updates for the complete resulting cookie set."""
    env_updates: dict[str, str | None] = {}
    for env_key, model_field in _HOYOLAB_COOKIE_MAP.values():
        effective = (
            model_updates[model_field]
            if model_field in model_updates
            else getattr(settings, model_field, None)
        )
        raw_val = (
            effective.get_secret_value().strip()
            if isinstance(effective, SecretStr)
            else ""
        )
        env_updates[env_key] = protect_secret(raw_val) if raw_val else None
    return env_updates


def _resolve_env_path(request: Request) -> Path:
    override = getattr(request.app.state, "env_file_path", None)
    if override is not None:
        return Path(override)
    return get_env_file_path()


def _apply_settings_update(
    request: Request,
    settings: Settings,
    *,
    env_updates: dict[str, str | None],
    model_updates: dict[str, Any],
    cookie_storage: CookieStorageMode | None = None,
    invalidate_credentials: bool = False,
) -> Settings:
    storage_changed = (
        cookie_storage is not None and cookie_storage != _resolve_cookie_storage(request, settings)
    )
    updated_settings = settings.model_copy(update=model_updates)
    with request.app.state.prepare_hotkeys(updated_settings, set(model_updates)):
        if env_updates:
            _update_env_file(_resolve_env_path(request), env_updates)
    if model_updates:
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
        update_service = getattr(request.app.state, "update_service", None)
        if update_service is not None and hasattr(update_service, "update_settings"):
            update_service.update_settings(updated_settings)
        artifact_service = getattr(request.app.state, "artifact_service", None)
        if artifact_service is not None:
            if hasattr(artifact_service, "update_settings"):
                artifact_service.update_settings(updated_settings)
            elif hasattr(artifact_service, "settings"):
                artifact_service.settings = updated_settings
        tracker = getattr(request.app.state, "tracker_service", None)
        if tracker is not None:
            tracker.update_capture_settings(updated_settings)
        request.app.state.overlay.refresh(updated_settings)
        settings = updated_settings
    if cookie_storage is not None:
        request.app.state.cookie_storage = cookie_storage
    if invalidate_credentials or storage_changed:
        prev_gen = int(getattr(request.app.state, "settings_generation", 0))
        request.app.state.settings_generation = prev_gen + 1
    return settings


@router.post("/desktop/activate", dependencies=[Depends(require_local_action("api"))])
async def activate_desktop(request: Request) -> dict[str, bool]:
    state = request.app.state
    activate = getattr(state, "activate_desktop", None)
    if not activate or not getattr(state, "desktop_id", None):
        raise HTTPException(409, detail="No running desktop owner.")
    if not await asyncio.to_thread(activate):
        raise HTTPException(503, detail="Could not open the managed desktop window.")
    state.overlay.refresh(state.settings)
    return {"active": state.overlay.active}


@router.get("/overlay/status")
async def overlay_status(request: Request) -> dict[str, bool | str | None]:
    overlay = request.app.state.overlay
    return {"active": overlay.active, "error": overlay.error}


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

    artifact = payload.artifact_hotkey or settings.ARTIFACT_HOTKEY
    key = payload.overlay_hotkey or settings.OVERLAY_HOTKEY
    enabled = (
        settings.OVERLAY_ENABLED if payload.overlay_enabled is None else payload.overlay_enabled
    )
    if artifact == key and not enabled and payload.artifact_hotkey and not payload.overlay_hotkey:
        # Older clients only send the artifact binding. Keep its previous key free for the overlay.
        previous = settings.ARTIFACT_HOTKEY
        if previous != artifact and re.fullmatch(r"F(?:[1-9]|1[01])", previous):
            key = previous
        else:
            key = "F10" if artifact != "F10" else "F9"
    if artifact == key and (enabled or payload.overlay_hotkey is not None):
        raise HTTPException(422, detail="Choose different artifact and overlay hotkeys.")
    if payload.overlay_enabled is not None:
        if enabled and request.app.state.overlay.window is None:
            raise HTTPException(409, detail="Use the Windows tray launcher in live mode.")
        env_updates["OVERLAY_ENABLED"] = str(enabled).lower()
        model_updates["OVERLAY_ENABLED"] = enabled
    if payload.overlay_hotkey is not None or key != settings.OVERLAY_HOTKEY:
        env_updates["OVERLAY_HOTKEY"] = key
        model_updates["OVERLAY_HOTKEY"] = key
    if payload.overlay_opacity is not None:
        opacity = clamp_opacity(payload.overlay_opacity)
        env_updates["OVERLAY_OPACITY"] = str(opacity)
        model_updates["OVERLAY_OPACITY"] = opacity

    if payload.hdr_mode is not None:
        env_updates["HDR_MODE"] = payload.hdr_mode
        model_updates["HDR_MODE"] = payload.hdr_mode

    if payload.monitor_index is not None:
        env_updates["MONITOR_INDEX"] = str(payload.monitor_index)
        model_updates["MONITOR_INDEX"] = payload.monitor_index

    if payload.clear_genshin_uid:
        env_updates["GENSHIN_UID"] = None
        model_updates["GENSHIN_UID"] = None
    elif payload.genshin_uid is not None:
        env_updates["GENSHIN_UID"] = str(payload.genshin_uid)
        model_updates["GENSHIN_UID"] = payload.genshin_uid

    incoming_cookies = _manual_cookie_updates(payload)
    invalidate_credentials = False
    if payload.clear_hoyolab_cookies:
        for env_key in _HOYOLAB_ENV_KEYS:
            env_updates[env_key] = None
            model_updates[env_key] = None
        next_cookie_storage = "none"
        invalidate_credentials = True
    elif incoming_cookies:
        persist = bool(payload.persist_cookies)
        if _has_valid_cookie_pair(incoming_cookies):
            for _env_k, model_field in _HOYOLAB_COOKIE_MAP.values():
                model_updates[model_field] = None
        for cookie_key, cookie_val in incoming_cookies.items():
            _env_k, model_field = _HOYOLAB_COOKIE_MAP[cookie_key]
            model_updates[model_field] = SecretStr(cookie_val)
        if persist:
            env_updates.update(
                _build_persisted_cookie_env_updates(settings, model_updates)
            )
        elif _resolve_env_path(request).is_file():
            for env_key in _HOYOLAB_ENV_KEYS:
                env_updates[env_key] = None
        next_cookie_storage = "env" if persist else "session"
        invalidate_credentials = True
    elif payload.persist_cookies is not None and settings.has_valid_cookie_pair():
        current_storage = _resolve_cookie_storage(request, settings)
        if payload.persist_cookies is False and current_storage == "env":
            for env_key in _HOYOLAB_ENV_KEYS:
                env_updates[env_key] = None
            next_cookie_storage = "session"
        elif payload.persist_cookies is True:
            env_updates.update(
                _build_persisted_cookie_env_updates(settings, model_updates)
            )
            next_cookie_storage = "env"

    settings = _apply_settings_update(
        request,
        settings,
        env_updates=env_updates,
        model_updates=model_updates,
        cookie_storage=next_cookie_storage,
        invalidate_credentials=invalidate_credentials,
    )
    return _to_settings_response(request, settings)


@router.post("/settings/sign-in/cancel", status_code=204)
async def cancel_sign_in(request: Request, attempt_id: UUID4) -> Response:
    state = request.app.state
    pending: _PendingSignIn | None = getattr(state, "pending_sign_in", None)
    if pending is not None and pending.attempt_id == attempt_id:
        pending.cancelled = True
        await pending.finished.wait()
    else:
        # A proxy can deliver the cancellation before the original POST.
        if not hasattr(state, "cancelled_sign_ins"):
            state.cancelled_sign_ins = deque(maxlen=16)
        state.cancelled_sign_ins.append(attempt_id)
    return Response(status_code=204)


@router.post("/settings/sign-in", response_model=AppSettingsResponse)
async def sign_in_hoyolab(
    payload: SignInRequest, request: Request, attempt_id: UUID4 | None = None
) -> AppSettingsResponse:
    state = request.app.state
    if attempt_id in getattr(state, "cancelled_sign_ins", ()):
        raise HTTPException(400, detail="Sign-in cancelled.")
    if getattr(state, "pending_sign_in", None) is not None:
        raise HTTPException(409, detail="Sign-in already in progress.")
    pending = state.pending_sign_in = _PendingSignIn(attempt_id)
    start_gen = getattr(state, "settings_generation", 0)

    async def cancelled() -> bool:
        return await request.is_disconnected() or pending.cancelled

    try:
        header = await hoyolab_signin.sign_in(cancelled)
        if await cancelled():
            raise hoyolab_signin.SignInCancelled
        if getattr(state, "settings_generation", 0) != start_gen:
            raise HTTPException(409, detail="Connection changed during sign-in.")
        extracted = parse_hoyolab_cookie_header(header.get_secret_value())
        return _connect_session(request, extracted, payload.persist_cookies)
    except hoyolab_signin.SignInCancelled:
        raise HTTPException(400, detail="Sign-in cancelled.") from None
    except TimeoutError:
        raise HTTPException(408, detail="Sign-in timed out.") from None
    except hoyolab_signin.SignInUnavailable:
        raise HTTPException(503, detail="WebView2 sign-in unavailable.") from None
    finally:
        state.pending_sign_in = None
        pending.finished.set()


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
    if current_gen != start_gen:
        raise HTTPException(409, detail="Connection changed during import.")

    return _connect_session(request, extracted, payload.persist_cookies)


def _connect_session(
    request: Request, extracted: dict[str, str], persist: bool
) -> AppSettingsResponse:
    if not _has_valid_cookie_pair(extracted):
        raise _incomplete_session()
    current_settings: Settings = request.app.state.settings
    env_updates: dict[str, str | None] = {}
    model_updates: dict[str, Any] = {
        model_field: None for _env_k, model_field in _HOYOLAB_COOKIE_MAP.values()
    }
    for cookie_key, cookie_val in extracted.items():
        _env_k, model_field = _HOYOLAB_COOKIE_MAP[cookie_key]
        model_updates[model_field] = SecretStr(cookie_val)
    if persist:
        env_updates.update(
            _build_persisted_cookie_env_updates(current_settings, model_updates)
        )
    elif _resolve_env_path(request).is_file():
        for env_key in _HOYOLAB_ENV_KEYS:
            env_updates[env_key] = None

    settings = _apply_settings_update(
        request,
        current_settings,
        env_updates=env_updates,
        model_updates=model_updates,
        cookie_storage="env" if persist else "session",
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
            "Content-Disposition": (
                f'attachment; filename="genshin-companion-backup-{date_slug}.json"'
            ),
            "Cache-Control": "no-store",
        },
    )


@router.post("/backup/import", response_model=BackupImportResponse)
async def import_backup(
    request: Request,
    db: aiosqlite.Connection = Depends(get_db),
) -> BackupImportResponse:
    content_length = request.headers.get("content-length", "").strip()
    if content_length.isdigit() and int(content_length) > MAX_BACKUP_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Backup payload exceeds maximum allowed size.",
        )

    chunks: list[bytes] = []
    total_bytes = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total_bytes += len(chunk)
        if total_bytes > MAX_BACKUP_IMPORT_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Backup payload exceeds maximum allowed size.",
            )
        chunks.append(chunk)
    raw_body = b"".join(chunks)

    try:
        payload = BackupPayload.model_validate_json(raw_body)
    except ValidationError as exc:
        clean_errors = [
            {"type": err.get("type"), "loc": err.get("loc"), "msg": err.get("msg")}
            for err in exc.errors()
        ]
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=clean_errors,
        ) from exc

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
