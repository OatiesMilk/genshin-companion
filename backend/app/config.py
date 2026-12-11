from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = Path(__file__).resolve().parent / "data"
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "user" / "companion.db"

_COOKIE_KV_RE = re.compile(
    r"(?i)(?:['\"])?\b(HOYOLAB_LTUID|HOYOLAB_LTOKEN|HOYOLAB_LTUID_V2|HOYOLAB_LTOKEN_V2|"
    r"HOYOLAB_LTMID_V2|ltuid_v2|ltoken_v2|ltmid_v2|ltuid|ltoken|cookie_token_v2|cookie_token)\b"
    r"(?:['\"])?\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;'\"}]+)"
)

LIVE_MIN_CACHE_TTL_SECONDS = 300
LIVE_MAX_CACHE_TTL_SECONDS = 600
LIVE_MIN_ROSTER_CACHE_TTL_SECONDS = 900
LIVE_MAX_ROSTER_CACHE_TTL_SECONDS = 1800


def _empty_str_to_none(value: Any) -> Any:
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


class Settings(BaseSettings):
    """Application settings loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    MOCK_MODE: bool = True

    HOYOLAB_LTUID: SecretStr | None = None
    HOYOLAB_LTOKEN: SecretStr | None = None
    HOYOLAB_LTUID_V2: SecretStr | None = None
    HOYOLAB_LTOKEN_V2: SecretStr | None = None
    HOYOLAB_LTMID_V2: SecretStr | None = None

    GENSHIN_UID: int | None = None
    SERVER_REGION: str = ""
    HOYOLAB_CACHE_TTL_SECONDS: int = 300
    HOYOLAB_ROSTER_CACHE_TTL_SECONDS: int = 1200
    DATABASE_PATH: str = ""
    CORS_ORIGINS: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:4173,http://127.0.0.1:4173,"
        "http://localhost:8000,http://127.0.0.1:8000"
    )
    ARTIFACT_HOTKEY: str = "F9"
    ENABLE_HOTKEY: bool = True
    MONITOR_INDEX: int = Field(default=1, ge=1)
    ARTIFACTS_MOCK_FIXTURE: str = ""
    MAP_TRACKER_HZ: float = Field(default=8.0, ge=5.0, le=10.0)
    MAP_CONFIDENCE_THRESHOLD: float = Field(default=0.55, ge=0.0, le=1.0)
    MAP_SMOOTHING_ALPHA: float = Field(default=0.35, gt=0.0, le=1.0)
    MAP_REFERENCE_PATH: str = ""

    @field_validator("ARTIFACT_HOTKEY", mode="before")
    @classmethod
    def _normalize_hotkey(cls, value: Any) -> str:
        if value is None:
            return "F9"
        normalized = str(value).strip().upper()
        return normalized or "F9"

    @field_validator(
        "HOYOLAB_LTUID",
        "HOYOLAB_LTOKEN",
        "HOYOLAB_LTUID_V2",
        "HOYOLAB_LTOKEN_V2",
        "HOYOLAB_LTMID_V2",
        "GENSHIN_UID",
        mode="before",
    )
    @classmethod
    def _normalize_empty_optional(cls, value: Any) -> Any:
        return _empty_str_to_none(value)

    @property
    def effective_cache_ttl_seconds(self) -> int:
        if not self.MOCK_MODE:
            return max(
                LIVE_MIN_CACHE_TTL_SECONDS,
                min(LIVE_MAX_CACHE_TTL_SECONDS, int(self.HOYOLAB_CACHE_TTL_SECONDS)),
            )
        return max(0, int(self.HOYOLAB_CACHE_TTL_SECONDS))

    @property
    def effective_roster_cache_ttl_seconds(self) -> int:
        if not self.MOCK_MODE:
            return max(
                LIVE_MIN_ROSTER_CACHE_TTL_SECONDS,
                min(
                    LIVE_MAX_ROSTER_CACHE_TTL_SECONDS,
                    int(self.HOYOLAB_ROSTER_CACHE_TTL_SECONDS),
                ),
            )
        return max(0, int(self.HOYOLAB_ROSTER_CACHE_TTL_SECONDS))

    @property
    def resolved_database_path(self) -> str:
        raw = self.DATABASE_PATH.strip()
        if raw:
            return raw
        return str(DEFAULT_DB_PATH)

    @property
    def resolved_server_region(self) -> str:
        """Resolve player server region from SERVER_REGION or GENSHIN_UID (defaults to asia)."""
        raw = self.SERVER_REGION.strip().lower().replace("-", "_").replace("/", "_")
        aliases = {
            "asia": "asia",
            "os_asia": "asia",
            "america": "america",
            "na": "america",
            "os_usa": "america",
            "europe": "europe",
            "eu": "europe",
            "os_euro": "europe",
            "tw_hk_mo": "tw_hk_mo",
            "sar": "tw_hk_mo",
            "os_cht": "tw_hk_mo",
        }
        if raw in aliases:
            return aliases[raw]
        if self.GENSHIN_UID is not None:
            first_digit = str(self.GENSHIN_UID)[0]
            uid_map = {
                "6": "america",
                "7": "europe",
                "8": "asia",
                "9": "tw_hk_mo",
            }
            if first_digit in uid_map:
                return uid_map[first_digit]
        return "asia"

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]
        for same_origin in ("http://localhost:8000", "http://127.0.0.1:8000"):
            if same_origin not in origins:
                origins.append(same_origin)
        return origins

    def get_hoyolab_cookies(self) -> dict[str, str]:
        """Return configured non-empty HoYoLAB cookies without logging/exposing them."""
        cookies: dict[str, str] = {}
        mapping = (
            ("ltuid", self.HOYOLAB_LTUID),
            ("ltoken", self.HOYOLAB_LTOKEN),
            ("ltuid_v2", self.HOYOLAB_LTUID_V2),
            ("ltoken_v2", self.HOYOLAB_LTOKEN_V2),
            ("ltmid_v2", self.HOYOLAB_LTMID_V2),
        )
        for key, secret in mapping:
            if secret is not None:
                val = secret.get_secret_value().strip()
                if val:
                    cookies[key] = val
        return cookies

    def has_valid_cookie_pair(self) -> bool:
        cookies = self.get_hoyolab_cookies()
        has_legacy = bool(cookies.get("ltuid") and cookies.get("ltoken"))
        has_v2 = bool(
            cookies.get("ltuid_v2") and cookies.get("ltoken_v2")
        )
        return has_legacy or has_v2

    def sanitize_text(self, text: str) -> str:
        """Strip any cookie secret values or cookie key=value patterns from text."""
        sanitized = _COOKIE_KV_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", text)
        for secret in (
            self.HOYOLAB_LTUID,
            self.HOYOLAB_LTOKEN,
            self.HOYOLAB_LTUID_V2,
            self.HOYOLAB_LTOKEN_V2,
            self.HOYOLAB_LTMID_V2,
        ):
            if secret is not None:
                val = secret.get_secret_value().strip()
                if len(val) >= 3:
                    sanitized = sanitized.replace(val, "[REDACTED]")
        return sanitized


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
