"""Polite GitHub Releases update checker for packaged Genshin Companion builds."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import Settings
from app.paths import APP_VERSION
from app.schemas.health import UpdateCheckResponse, UpdateCheckStatus

logger = logging.getLogger(__name__)

DEFAULT_UPDATE_CACHE_TTL_SECONDS = 6 * 3600
MIN_MANUAL_CHECK_COOLDOWN_SECONDS = 60

_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SEMVER_RE = re.compile(
    r"^[vV]?(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
_ALLOWED_GITHUB_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)


def is_valid_github_repo(repo: str) -> bool:
    """Return True if repo is a valid 'owner/name' GitHub repository slug."""
    cleaned = repo.strip()
    if not _GITHUB_REPO_RE.match(cleaned):
        return False
    owner, name = cleaned.split("/", 1)
    return not (owner in (".", "..") or name in (".", "..") or ".." in cleaned)


def parse_semver(tag: str) -> tuple[int, int, int, bool] | None:
    """Parse a release tag into (major, minor, patch, is_prerelease)."""
    cleaned = tag.strip()
    match = _SEMVER_RE.match(cleaned)
    if not match:
        return None
    core = cleaned.split("+", 1)[0]
    is_prerelease = "-" in core
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        is_prerelease,
    )


def is_newer_version(latest_tag: str, current_version: str) -> bool:
    """Return True if latest_tag is a newer stable release than current_version."""
    latest_parsed = parse_semver(latest_tag)
    current_parsed = parse_semver(current_version)
    if latest_parsed is None or current_parsed is None:
        return False
    l_maj, l_min, l_pat, l_pre = latest_parsed
    c_maj, c_min, c_pat, c_pre = current_parsed
    if l_pre:
        return False
    return (l_maj, l_min, l_pat, not l_pre) > (c_maj, c_min, c_pat, not c_pre)


def is_safe_github_url(url: str | None) -> bool:
    """Allow only clean HTTPS URLs on official GitHub release/asset hosts."""
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or "\\" in cleaned:
        return False
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port not in (None, 443):
        return False
    host = (parsed.hostname or "").lower()
    return host in _ALLOWED_GITHUB_HOSTS


def pick_release_download(
    assets: Any,
    release_url: str | None,
) -> tuple[str | None, str | None]:
    """Select the preferred Windows installer (.exe), any .exe, or .zip asset URL."""
    best_priority = 99
    best_url: str | None = None
    best_name: str | None = None

    if isinstance(assets, list):
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "").strip()
            raw_url = asset.get("browser_download_url")
            if not name or not isinstance(raw_url, str) or not is_safe_github_url(raw_url):
                continue
            lower_name = name.lower()
            if lower_name.endswith(".exe") and (
                "setup" in lower_name or "installer" in lower_name
            ):
                priority = 1
            elif lower_name.endswith(".exe"):
                priority = 2
            elif lower_name.endswith(".zip"):
                priority = 3
            else:
                continue

            if priority < best_priority:
                best_priority = priority
                best_url = raw_url.strip()
                best_name = name

    if best_url is not None:
        return best_url, best_name

    safe_release = (
        release_url.strip()
        if isinstance(release_url, str) and is_safe_github_url(release_url)
        else None
    )
    return safe_release, None


class UpdateCheckService:
    """Checks GitHub Releases for newer builds with caching and offline safety."""

    def __init__(
        self,
        settings: Settings,
        *,
        current_version: str = APP_VERSION,
        fetcher: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        clock: Callable[[], datetime] | None = None,
        cache_ttl_seconds: int = DEFAULT_UPDATE_CACHE_TTL_SECONDS,
        manual_cooldown_seconds: int = MIN_MANUAL_CHECK_COOLDOWN_SECONDS,
    ) -> None:
        self._settings = settings
        self._current_version = current_version
        self._custom_fetcher = fetcher
        self._clock = clock or (lambda: datetime.now(UTC))
        self._cache_ttl_seconds = max(0, int(cache_ttl_seconds))
        self._manual_cooldown_seconds = max(0, int(manual_cooldown_seconds))
        self._lock = asyncio.Lock()

        self._cached_response: UpdateCheckResponse | None = None
        self._cached_at: datetime | None = None
        self._last_attempt_at: datetime | None = None

    def update_settings(self, new_settings: Settings) -> None:
        repo_changed = new_settings.GITHUB_REPO.strip() != self._settings.GITHUB_REPO.strip()
        mock_changed = new_settings.MOCK_MODE != self._settings.MOCK_MODE
        self._settings = new_settings
        if repo_changed or mock_changed:
            self._cached_response = None
            self._cached_at = None
            self._last_attempt_at = None

    async def _fetch_release_json(self, api_url: str) -> dict[str, Any]:
        if self._custom_fetcher is not None:
            return await self._custom_fetcher(api_url)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"GenshinCompanion/{self._current_version}",
        }
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
            resp = await client.get(api_url, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        if not isinstance(data, dict):
            raise ValueError("Unexpected GitHub release payload.")
        return data

    async def check_for_updates(self, *, force: bool = False) -> UpdateCheckResponse:
        async with self._lock:
            now = self._clock()
            repo = self._settings.GITHUB_REPO.strip()

            if not repo or not is_valid_github_repo(repo):
                return UpdateCheckResponse(
                    current_version=self._current_version,
                    status="unconfigured",
                    update_available=False,
                    checked_at=now,
                    repo="",
                    message="Update repository is not configured yet.",
                )

            if self._settings.MOCK_MODE and self._custom_fetcher is None:
                return UpdateCheckResponse(
                    current_version=self._current_version,
                    status="offline_mock",
                    update_available=False,
                    checked_at=now,
                    repo=repo,
                    message="Update checks are disabled in offline mock mode.",
                )

            ttl = self._manual_cooldown_seconds if force else self._cache_ttl_seconds
            if self._cached_response is not None and self._cached_at is not None:
                age = max(0.0, (now - self._cached_at).total_seconds())
                if age < ttl:
                    return self._cached_response

            if self._last_attempt_at is not None:
                since_attempt = max(0.0, (now - self._last_attempt_at).total_seconds())
                if since_attempt < self._manual_cooldown_seconds:
                    return UpdateCheckResponse(
                        current_version=self._current_version,
                        status="error",
                        update_available=False,
                        checked_at=now,
                        repo=repo,
                        message="Update check is cooling down after a recent failure.",
                    )

            self._last_attempt_at = now
            api_url = f"https://api.github.com/repos/{repo}/releases/latest"
            try:
                payload = await self._fetch_release_json(api_url)
                if not isinstance(payload, dict):
                    raise ValueError("Unexpected GitHub release payload.")
            except Exception as exc:
                sanitized = self._settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("GitHub update check failed: %s", sanitized)
                self._cached_response = None
                self._cached_at = None
                return UpdateCheckResponse(
                    current_version=self._current_version,
                    status="error",
                    update_available=False,
                    checked_at=now,
                    repo=repo,
                    message="Could not reach GitHub Releases right now.",
                )

            tag_name = str(payload.get("tag_name") or "").strip()
            parsed_latest = parse_semver(tag_name)
            latest_version = (
                tag_name.lstrip("vV")
                if parsed_latest is not None
                else (tag_name or None)
            )
            raw_html = payload.get("html_url")
            release_url = (
                raw_html.strip()
                if isinstance(raw_html, str) and is_safe_github_url(raw_html)
                else None
            )
            download_url, asset_name = pick_release_download(
                payload.get("assets"),
                release_url,
            )
            raw_pub = payload.get("published_at")
            published_at = (
                raw_pub.strip()
                if isinstance(raw_pub, str) and raw_pub.strip()
                else None
            )
            update_available = is_newer_version(tag_name, self._current_version)
            status: UpdateCheckStatus = (
                "update_available" if update_available else "up_to_date"
            )
            message = (
                f"Update v{latest_version} is available."
                if update_available and latest_version
                else "You're running the latest version."
            )

            result = UpdateCheckResponse(
                current_version=self._current_version,
                latest_version=latest_version,
                update_available=update_available,
                status=status,
                release_url=release_url,
                download_url=download_url,
                asset_name=asset_name,
                published_at=published_at,
                checked_at=now,
                repo=repo,
                message=message,
            )
            self._cached_response = result
            self._cached_at = now
            return result
