from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from app import paths
from app.dpapi import is_dpapi_value, unprotect_secret
from app.paths import (
    get_backend_dir,
    get_bundle_root,
    get_env_files,
    get_map_user_dir,
    get_static_data_dir,
    get_user_data_dir,
)

CANONICAL_GITHUB_REPO = "OatiesMilk/genshin-companion"


def resolve_app_port() -> int:
    """Resolve the active local HTTP/WS listening port (defaults to 8000)."""
    raw = os.environ.get("GENSHIN_COMPANION_PORT", "").strip()
    if raw:
        try:
            port = int(raw)
            if 1024 <= port <= 65535:
                return port
        except ValueError:
            pass
    return 8000

BACKEND_DIR = get_backend_dir()
PROJECT_ROOT = get_bundle_root()
DATA_DIR = get_static_data_dir()
DEFAULT_DB_PATH = get_user_data_dir() / "companion.db"

_DEFAULT_ENV_FILE_SENTINEL = "__GENSHIN_COMPANION_DEFAULT_ENV_FILES__"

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


class _PackagedDefaultsSettingsSource(PydanticBaseSettingsSource):
    """Lowest-priority runtime defaults for frozen builds (below init, env, and .env)."""

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        if not paths.is_frozen():
            return {}
        defaults: dict[str, Any] = {"MOCK_MODE": False}
        teyvat_png = get_map_user_dir() / "teyvat.png"
        if teyvat_png.is_file():
            defaults["MAP_REFERENCE_PATH"] = str(teyvat_png)
        return defaults


HdrMode = Literal["auto", "on", "off"]


class Settings(BaseSettings):
    """Application settings loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=_DEFAULT_ENV_FILE_SENTINEL,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        resolved_dotenv = dotenv_settings
        if getattr(dotenv_settings, "env_file", None) == _DEFAULT_ENV_FILE_SENTINEL:
            resolved_dotenv = DotEnvSettingsSource(
                settings_cls,
                env_file=get_env_files(),
                env_file_encoding="utf-8",
            )
        return (
            init_settings,
            env_settings,
            resolved_dotenv,
            file_secret_settings,
            _PackagedDefaultsSettingsSource(settings_cls),
        )

    MOCK_MODE: bool = True
    GITHUB_REPO: str = "OatiesMilk/genshin-companion"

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
    OVERLAY_ENABLED: bool = False
    OVERLAY_HOTKEY: str = "F10"
    OVERLAY_OPACITY: int = Field(default=90, ge=75, le=100)
    HDR_MODE: HdrMode = "auto"
    MONITOR_INDEX: int = Field(default=1, ge=1)
    ARTIFACTS_MOCK_FIXTURE: str = ""
    MAP_TRACKER_HZ: float = Field(default=8.0, ge=5.0, le=10.0)
    MAP_CONFIDENCE_THRESHOLD: float = Field(default=0.55, ge=0.0, le=1.0)
    MAP_SMOOTHING_ALPHA: float = Field(default=0.35, gt=0.0, le=1.0)
    MAP_REFERENCE_PATH: str = ""

    @field_validator("OVERLAY_HOTKEY", mode="before")
    @classmethod
    def _overlay_key(cls, value: Any) -> str:
        key = str(value).strip().upper()
        if not re.fullmatch(r"F(?:[1-9]|1[01])", key):
            raise ValueError("Overlay hotkey must be F1 through F11.")
        return key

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
        mode="before",
    )
    @classmethod
    def _decrypt_and_normalize_cookie(cls, value: Any) -> Any:
        cleaned = _empty_str_to_none(value)
        if isinstance(cleaned, str) and is_dpapi_value(cleaned):
            return _empty_str_to_none(unprotect_secret(cleaned))
        return cleaned

    @field_validator(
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
        return str(get_user_data_dir() / "companion.db")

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
    def effective_github_repo(self) -> str:
        """Return the canonical repo in frozen builds; allow .env override only in dev."""
        if paths.is_frozen():
            return CANONICAL_GITHUB_REPO
        return self.GITHUB_REPO.strip()

    @property
    def cors_origins_list(self) -> list[str]:
        port = resolve_app_port()
        same_origins = [f"http://localhost:{port}", f"http://127.0.0.1:{port}"]
        if paths.is_frozen():
            return same_origins
        origins = [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]
        for same_origin in same_origins:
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
