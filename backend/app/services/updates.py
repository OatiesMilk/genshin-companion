"""Polite GitHub Releases update checker for packaged Genshin Companion builds."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import Settings
from app.paths import APP_VERSION, get_install_mode, get_updates_dir
from app.schemas.health import (
    InstallMode,
    UpdateCheckResponse,
    UpdateCheckStatus,
    UpdateInstallState,
    UpdateInstallStatusResponse,
)

logger = logging.getLogger(__name__)

DEFAULT_UPDATE_CACHE_TTL_SECONDS = 6 * 3600
MIN_MANUAL_CHECK_COOLDOWN_SECONDS = 60
_MAX_INSTALLER_BYTES = 512 * 1024 * 1024
_MAX_CHECKSUM_BYTES = 1 * 1024 * 1024
_MAX_RELEASE_JSON_BYTES = 2 * 1024 * 1024
_MAX_REDIRECT_HOPS = 5

_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_INSTALLER_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.exe$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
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


class UpdateInstallError(RuntimeError):
    """Raised when downloading, verifying, or applying an update is disallowed or fails."""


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


def is_safe_github_url(url: str | None, *, repo: str | None = None) -> bool:
    """Allow only clean HTTPS URLs on official GitHub release/asset hosts."""
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or "\\" in cleaned:
        return False
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in cleaned):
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
    if host not in _ALLOWED_GITHUB_HOSTS:
        return False
    if host == "github.com" and repo and is_valid_github_repo(repo):
        expected_prefix = f"/{repo.strip().lower()}/releases/"
        if not parsed.path.lower().startswith(expected_prefix):
            return False
    return True


def is_safe_installer_filename(name: str | None) -> bool:
    """Allow only clean basename Setup .exe filenames with no path separators or traversal."""
    if not name or not isinstance(name, str):
        return False
    cleaned = name.strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        return False
    if not _SAFE_INSTALLER_FILENAME_RE.match(cleaned):
        return False
    lowered = cleaned.lower()
    return "setup" in lowered or "installer" in lowered


def pick_checksum_asset(assets: Any, *, repo: str | None = None) -> str | None:
    """Return the safe HTTPS download URL for SHA256SUMS.txt if present on the release."""
    if not isinstance(assets, list):
        return None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip().lower()
        raw_url = asset.get("browser_download_url")
        if (
            name == "sha256sums.txt"
            and isinstance(raw_url, str)
            and is_safe_github_url(raw_url, repo=repo)
        ):
            return raw_url.strip()
    return None


def parse_sha256sums(content: str, asset_name: str) -> str | None:
    """Parse standard sha256sum output lines for asset_name and return lowercase 64-char hex."""
    target = asset_name.strip().lstrip("./").casefold()
    if not target or not isinstance(content, str):
        return None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, filename = parts[0].strip(), parts[1].strip()
        if not _SHA256_HEX_RE.match(digest):
            continue
        if filename.startswith("*"):
            filename = filename[1:]
        filename = filename.lstrip("./").strip()
        if filename.casefold() == target:
            return digest.lower()
    return None


def signal_self_shutdown(pid: int | None = None) -> bool:
    """Signal this process's tray launcher shutdown event on Windows."""
    if sys.platform != "win32":
        return False
    try:
        from ctypes import wintypes

        target_pid = os.getpid() if pid is None else pid
        event_name = f"Local\\GenshinCompanion_Shutdown_PID_{target_pid}"
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        event_modify_state = 0x0002
        handle = kernel32.OpenEventW(event_modify_state, False, event_name)
        if not handle:
            return False
        try:
            return bool(kernel32.SetEvent(handle))
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False


def _launch_installer_detached(cmd: list[str]) -> None:
    """Spawn the verified installer EXE detached from the companion process."""
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
    subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )


def _sha256_file(path: Path) -> str:
    """Compute hex SHA-256 of a file cleanly in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def pick_release_download(
    assets: Any,
    release_url: str | None,
    *,
    repo: str | None = None,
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
            if (
                not name
                or not isinstance(raw_url, str)
                or not is_safe_github_url(raw_url, repo=repo)
            ):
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
        if isinstance(release_url, str) and is_safe_github_url(release_url, repo=repo)
        else None
    )
    return safe_release, None


class UpdateCheckService:
    """Checks GitHub Releases and performs verified in-app installer updates."""

    def __init__(
        self,
        settings: Settings,
        *,
        current_version: str = APP_VERSION,
        fetcher: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        clock: Callable[[], datetime] | None = None,
        cache_ttl_seconds: int = DEFAULT_UPDATE_CACHE_TTL_SECONDS,
        manual_cooldown_seconds: int = MIN_MANUAL_CHECK_COOLDOWN_SECONDS,
        updates_dir: Path | None = None,
        install_mode_resolver: Callable[[], InstallMode] | None = None,
        install_dir_resolver: Callable[[], Path] | None = None,
        stream_fetcher: (
            Callable[[str], Awaitable[tuple[int | None, AsyncIterator[bytes]]]] | None
        ) = None,
        text_fetcher: Callable[[str], Awaitable[str]] | None = None,
        installer_launcher: Callable[[list[str]], None] | None = None,
        shutdown_trigger: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._current_version = current_version
        self._custom_fetcher = fetcher
        self._clock = clock or (lambda: datetime.now(UTC))
        self._cache_ttl_seconds = max(0, int(cache_ttl_seconds))
        self._manual_cooldown_seconds = max(0, int(manual_cooldown_seconds))
        self._updates_dir = updates_dir
        self._install_mode_resolver = install_mode_resolver or get_install_mode
        self._install_dir_resolver = install_dir_resolver or (
            lambda: Path(sys.executable).resolve().parent
        )
        self._custom_stream_fetcher = stream_fetcher
        self._custom_text_fetcher = text_fetcher
        self._installer_launcher = installer_launcher or _launch_installer_detached
        self._shutdown_trigger = shutdown_trigger or (lambda: signal_self_shutdown())

        self._lock = asyncio.Lock()
        self._install_lock = asyncio.Lock()

        self._cached_response: UpdateCheckResponse | None = None
        self._cached_at: datetime | None = None
        self._last_attempt_at: datetime | None = None

        self._latest_installer_url: str | None = None
        self._latest_asset_name: str | None = None
        self._latest_checksum_url: str | None = None
        self._latest_version: str | None = None
        self._can_auto_update: bool = False

        self._install_state: UpdateInstallState = "idle"
        self._server_instance_id: str = uuid.uuid4().hex
        self._target_version: str | None = None
        self._staged_asset_name: str | None = None
        self._staged_path: Path | None = None
        self._staged_sha256: str | None = None
        self._downloaded_bytes: int = 0
        self._total_bytes: int | None = None
        self._progress_percent: float | None = None
        self._install_message: str | None = None
        self._download_task: asyncio.Task[None] | None = None

    def _resolved_updates_dir(self) -> Path:
        return self._updates_dir if self._updates_dir is not None else get_updates_dir()

    def update_settings(self, new_settings: Settings) -> None:
        repo_changed = new_settings.effective_github_repo != self._settings.effective_github_repo
        mock_changed = new_settings.MOCK_MODE != self._settings.MOCK_MODE
        self._settings = new_settings
        if repo_changed or mock_changed:
            self._cached_response = None
            self._cached_at = None
            self._last_attempt_at = None
            self._latest_installer_url = None
            self._latest_asset_name = None
            self._latest_checksum_url = None
            self._latest_version = None
            self._can_auto_update = False

    async def aclose(self) -> None:
        """Cancel any active background download cleanly during shutdown."""
        task = self._download_task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    @staticmethod
    async def _read_limited_stream(
        resp: httpx.Response,
        *,
        max_bytes: int,
        limit_error: str,
    ) -> bytes:
        raw_len = resp.headers.get("content-length", "").strip()
        if raw_len.isdigit() and int(raw_len) > max_bytes:
            raise UpdateInstallError(limit_error)
        chunks: list[bytes] = []
        downloaded = 0
        async for chunk in resp.aiter_bytes(65536):
            if not chunk:
                continue
            downloaded += len(chunk)
            if downloaded > max_bytes:
                raise UpdateInstallError(limit_error)
            chunks.append(chunk)
        return b"".join(chunks)

    async def _fetch_release_json(self, api_url: str) -> dict[str, Any]:
        if self._custom_fetcher is not None:
            return await self._custom_fetcher(api_url)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"GenshinCompanion/{self._current_version}",
        }
        async with (
            httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client,
            client.stream("GET", api_url, headers=headers) as resp,
        ):
            resp.raise_for_status()
            raw_bytes = await self._read_limited_stream(
                resp,
                max_bytes=_MAX_RELEASE_JSON_BYTES,
                limit_error="Release metadata payload exceeded maximum allowed size.",
            )
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Unexpected GitHub release payload.")
        return data

    async def _fetch_text_with_safe_redirects(self, start_url: str) -> str:
        if self._custom_text_fetcher is not None:
            return await self._custom_text_fetcher(start_url)
        repo = self._settings.effective_github_repo
        if not is_safe_github_url(start_url, repo=repo):
            raise UpdateInstallError("Unsafe checksum download URL.")

        url = start_url
        headers = {"User-Agent": f"GenshinCompanion/{self._current_version}"}
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            for _ in range(_MAX_REDIRECT_HOPS + 1):
                async with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location", "").strip()
                        if not location:
                            raise UpdateInstallError("Redirect response missing Location header.")
                        next_url = urljoin(url, location)
                        if not is_safe_github_url(next_url, repo=repo):
                            raise UpdateInstallError("Blocked unsafe checksum redirect host.")
                        url = next_url
                        continue
                    resp.raise_for_status()
                    raw_bytes = await self._read_limited_stream(
                        resp,
                        max_bytes=_MAX_CHECKSUM_BYTES,
                        limit_error="Checksum file exceeded maximum allowed size.",
                    )
                    return raw_bytes.decode("utf-8", errors="replace")
        raise UpdateInstallError("Too many redirects while fetching checksums.")

    async def _download_with_safe_redirects(
        self,
        start_url: str,
        part_path: Path,
    ) -> str:
        """Stream installer bytes into part_path while verifying redirect hosts and hashing."""
        digest = hashlib.sha256()

        if self._custom_stream_fetcher is not None:
            total_bytes, stream = await self._custom_stream_fetcher(start_url)
            self._total_bytes = total_bytes
            downloaded = 0
            with part_path.open("wb") as fh:
                async for chunk in stream:
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > _MAX_INSTALLER_BYTES:
                        raise UpdateInstallError("Installer exceeded maximum allowed size.")
                    fh.write(chunk)
                    digest.update(chunk)
                    self._downloaded_bytes = downloaded
                    if total_bytes and total_bytes > 0:
                        self._progress_percent = min(
                            99.0,
                            round((downloaded / total_bytes) * 100.0, 1),
                        )
            return digest.hexdigest()

        repo = self._settings.effective_github_repo
        if not is_safe_github_url(start_url, repo=repo):
            raise UpdateInstallError("Unsafe installer download URL.")

        url = start_url
        headers = {"User-Agent": f"GenshinCompanion/{self._current_version}"}
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=15.0, read=60.0, write=15.0, pool=15.0),
            follow_redirects=False,
        ) as client:
            for _ in range(_MAX_REDIRECT_HOPS + 1):
                async with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location", "").strip()
                        if not location:
                            raise UpdateInstallError("Redirect response missing Location header.")
                        next_url = urljoin(url, location)
                        if not is_safe_github_url(next_url, repo=repo):
                            raise UpdateInstallError("Blocked unsafe installer redirect host.")
                        url = next_url
                        continue
                    resp.raise_for_status()
                    raw_len = resp.headers.get("content-length", "").strip()
                    total_bytes: int | None = None
                    if raw_len.isdigit():
                        parsed_len = int(raw_len)
                        if parsed_len > _MAX_INSTALLER_BYTES:
                            raise UpdateInstallError("Installer exceeds maximum allowed size.")
                        total_bytes = parsed_len
                    self._total_bytes = total_bytes
                    downloaded = 0
                    with part_path.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(65536):
                            if not chunk:
                                continue
                            downloaded += len(chunk)
                            if downloaded > _MAX_INSTALLER_BYTES:
                                raise UpdateInstallError(
                                    "Installer exceeded maximum allowed size."
                                )
                            fh.write(chunk)
                            digest.update(chunk)
                            self._downloaded_bytes = downloaded
                            if total_bytes and total_bytes > 0:
                                self._progress_percent = min(
                                    99.0,
                                    round((downloaded / total_bytes) * 100.0, 1),
                                )
                    return digest.hexdigest()
        raise UpdateInstallError("Too many redirects while downloading installer.")

    async def check_for_updates(self, *, force: bool = False) -> UpdateCheckResponse:
        async with self._lock:
            now = self._clock()
            repo = self._settings.effective_github_repo
            install_mode = self._install_mode_resolver()

            if not repo or not is_valid_github_repo(repo):
                return UpdateCheckResponse(
                    current_version=self._current_version,
                    status="unconfigured",
                    update_available=False,
                    checked_at=now,
                    repo="",
                    message="Update repository is not configured yet.",
                    install_mode=install_mode,
                )

            if self._settings.MOCK_MODE and self._custom_fetcher is None:
                return UpdateCheckResponse(
                    current_version=self._current_version,
                    status="offline_mock",
                    update_available=False,
                    checked_at=now,
                    repo=repo,
                    message="Update checks are disabled in offline mock mode.",
                    install_mode=install_mode,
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
                        install_mode=install_mode,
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
                self._latest_installer_url = None
                self._latest_asset_name = None
                self._latest_checksum_url = None
                self._latest_version = None
                self._can_auto_update = False
                return UpdateCheckResponse(
                    current_version=self._current_version,
                    status="error",
                    update_available=False,
                    checked_at=now,
                    repo=repo,
                    message="Could not reach GitHub Releases right now.",
                    install_mode=install_mode,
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
                if isinstance(raw_html, str) and is_safe_github_url(raw_html, repo=repo)
                else None
            )
            assets = payload.get("assets")
            download_url, asset_name = pick_release_download(
                assets,
                release_url,
                repo=repo,
            )
            checksum_url = pick_checksum_asset(assets, repo=repo)
            raw_pub = payload.get("published_at")
            published_at = (
                raw_pub.strip()
                if isinstance(raw_pub, str) and raw_pub.strip()
                else None
            )
            update_available = is_newer_version(tag_name, self._current_version)
            can_auto_update = bool(
                update_available
                and install_mode == "installed"
                and download_url
                and is_safe_installer_filename(asset_name)
                and checksum_url is not None
            )
            status: UpdateCheckStatus = (
                "update_available" if update_available else "up_to_date"
            )
            message = (
                f"Update v{latest_version} is available."
                if update_available and latest_version
                else "You're running the latest version."
            )

            self._latest_installer_url = download_url if can_auto_update else None
            self._latest_asset_name = asset_name if can_auto_update else None
            self._latest_checksum_url = checksum_url if can_auto_update else None
            self._latest_version = latest_version
            self._can_auto_update = can_auto_update
            if (
                self._install_state == "ready"
                and self._target_version != latest_version
                and (self._download_task is None or self._download_task.done())
            ):
                self._install_state = "idle"
                self._staged_path = None
                self._staged_sha256 = None
                self._staged_asset_name = None
                self._target_version = None
                self._downloaded_bytes = 0
                self._total_bytes = None
                self._progress_percent = None
                self._install_message = None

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
                can_auto_update=can_auto_update,
                install_mode=install_mode,
                checksum_available=checksum_url is not None,
            )
            self._cached_response = result
            self._cached_at = now
            return result

    def get_install_status(self) -> UpdateInstallStatusResponse:
        """Return a snapshot of the current in-app update download/install state."""
        return UpdateInstallStatusResponse(
            state=self._install_state,
            target_version=self._target_version or self._latest_version,
            asset_name=self._staged_asset_name or self._latest_asset_name,
            downloaded_bytes=self._downloaded_bytes,
            total_bytes=self._total_bytes,
            progress_percent=self._progress_percent,
            message=self._install_message,
            can_auto_update=self._can_auto_update,
            install_mode=self._install_mode_resolver(),
            server_instance_id=self._server_instance_id,
        )

    async def _download_and_verify_task(
        self,
        *,
        version: str | None,
        asset_name: str,
        installer_url: str,
        checksum_url: str,
    ) -> None:
        updates_dir = self._resolved_updates_dir()
        part_path: Path | None = None
        try:
            if not is_safe_installer_filename(asset_name):
                raise UpdateInstallError("Refusing unsafe installer asset filename.")

            updates_dir.mkdir(parents=True, exist_ok=True)
            final_path = (updates_dir / asset_name).resolve()
            if final_path.parent != updates_dir.resolve():
                raise UpdateInstallError("Invalid installer staging path.")

            checksums_text = await self._fetch_text_with_safe_redirects(checksum_url)
            expected_sha256 = parse_sha256sums(checksums_text, asset_name)
            if expected_sha256 is None:
                raise UpdateInstallError(
                    f"Missing SHA-256 entry for {asset_name} in SHA256SUMS.txt."
                )

            part_path = updates_dir / f"{asset_name}.{uuid.uuid4().hex}.part"
            actual_sha256 = await self._download_with_safe_redirects(installer_url, part_path)

            self._install_state = "verifying"
            self._install_message = "Verifying installer SHA-256 checksum..."
            if not hmac.compare_digest(actual_sha256.lower(), expected_sha256.lower()):
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
                with contextlib.suppress(OSError):
                    final_path.unlink(missing_ok=True)
                self._staged_path = None
                self._staged_sha256 = None
                self._install_state = "error"
                self._progress_percent = None
                self._install_message = (
                    "Downloaded installer failed SHA-256 verification and was deleted."
                )
                return

            os.replace(part_path, final_path)
            part_path = None
            self._staged_path = final_path
            self._staged_sha256 = actual_sha256.lower()
            self._staged_asset_name = asset_name
            self._target_version = version
            self._progress_percent = 100.0
            self._install_state = "ready"
            version_label = f"v{version}" if version else asset_name
            self._install_message = (
                f"{version_label} downloaded and SHA-256 verified. Ready to restart and install."
            )
        except asyncio.CancelledError:
            if part_path is not None:
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if part_path is not None:
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
            sanitized = self._settings.sanitize_text(f"{type(exc).__name__}: {exc}")
            logger.warning("In-app update download failed: %s", sanitized)
            self._staged_path = None
            self._staged_sha256 = None
            self._install_state = "error"
            self._progress_percent = None
            self._install_message = (
                str(exc)
                if isinstance(exc, UpdateInstallError)
                else "Update download failed. Please check your connection or download from GitHub."
            )

    async def start_download(self) -> UpdateInstallStatusResponse:
        """Start downloading and SHA-256 verifying the latest Setup installer in background."""
        if self._cached_response is None:
            await self.check_for_updates(force=False)

        async with self._install_lock:
            if self._install_state == "installing":
                return self.get_install_status()

            install_mode = self._install_mode_resolver()
            if install_mode != "installed":
                raise UpdateInstallError(
                    "Direct in-app updates require the Windows installer edition."
                )
            if (
                not self._can_auto_update
                or not self._latest_installer_url
                or not self._latest_asset_name
                or not self._latest_checksum_url
            ):
                raise UpdateInstallError(
                    "No verified in-app installer update is currently available."
                )

            if self._download_task is not None and not self._download_task.done():
                return self.get_install_status()

            if (
                self._install_state == "ready"
                and self._staged_path is not None
                and self._staged_path.is_file()
                and self._staged_sha256 is not None
                and self._target_version == self._latest_version
                and self._staged_asset_name == self._latest_asset_name
            ):
                return self.get_install_status()

            self._install_state = "downloading"
            self._target_version = self._latest_version
            self._staged_asset_name = self._latest_asset_name
            self._staged_path = None
            self._staged_sha256 = None
            self._downloaded_bytes = 0
            self._total_bytes = None
            self._progress_percent = 0.0
            version_label = f"v{self._latest_version}" if self._latest_version else "update"
            self._install_message = f"Downloading {version_label}..."

            self._download_task = asyncio.create_task(
                self._download_and_verify_task(
                    version=self._latest_version,
                    asset_name=self._latest_asset_name,
                    installer_url=self._latest_installer_url,
                    checksum_url=self._latest_checksum_url,
                )
            )
            return self.get_install_status()

    async def apply_staged_update(self) -> UpdateInstallStatusResponse:
        """Re-verify the staged installer and launch /SILENT /AUTOSTART=1 before quitting."""
        async with self._install_lock:
            if self._install_mode_resolver() != "installed":
                raise UpdateInstallError(
                    "Direct in-app updates require the Windows installer edition."
                )
            staged_path = self._staged_path
            expected_sha256 = self._staged_sha256
            if self._install_state != "ready" or staged_path is None or expected_sha256 is None:
                raise UpdateInstallError("No verified update installer is ready to apply.")

            try:
                updates_dir = self._resolved_updates_dir().resolve()
                resolved_staged = staged_path.resolve()
                is_valid_staged = (
                    resolved_staged.parent == updates_dir and resolved_staged.is_file()
                )
            except OSError as exc:
                sanitized = self._settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("Failed to access staged installer: %s", sanitized)
                is_valid_staged = False
                resolved_staged = staged_path

            if not is_valid_staged:
                self._install_state = "error"
                self._staged_path = None
                self._staged_sha256 = None
                self._progress_percent = None
                self._install_message = "Staged update installer could not be found on disk."
                raise UpdateInstallError(self._install_message)

            try:
                actual_sha256 = await asyncio.to_thread(_sha256_file, resolved_staged)
            except OSError as exc:
                sanitized = self._settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("Failed to verify staged installer: %s", sanitized)
                with contextlib.suppress(OSError):
                    resolved_staged.unlink(missing_ok=True)
                self._install_state = "error"
                self._staged_path = None
                self._staged_sha256 = None
                self._progress_percent = None
                self._install_message = (
                    "Could not verify the staged update installer because the file is locked or "
                    "unreadable. Click Download & Update to try again."
                )
                raise UpdateInstallError(self._install_message) from exc

            if not hmac.compare_digest(actual_sha256.lower(), expected_sha256.lower()):
                with contextlib.suppress(OSError):
                    resolved_staged.unlink(missing_ok=True)
                self._install_state = "error"
                self._staged_path = None
                self._staged_sha256 = None
                self._progress_percent = None
                self._install_message = "Staged installer failed integrity check before launch."
                raise UpdateInstallError(self._install_message)

            install_dir = self._install_dir_resolver().resolve()
            cmd = [
                str(resolved_staged),
                "/SILENT",
                "/NORESTART",
                f"/DIR={install_dir}",
                "/AUTOSTART=1",
            ]
            try:
                self._installer_launcher(cmd)
            except OSError as exc:
                sanitized = self._settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("Failed to launch update installer: %s", sanitized)
                with contextlib.suppress(OSError):
                    resolved_staged.unlink(missing_ok=True)
                self._install_state = "error"
                self._staged_path = None
                self._staged_sha256 = None
                self._progress_percent = None
                self._install_message = (
                    "Could not launch the update installer. "
                    "Please download and run it manually from GitHub Releases."
                )
                raise UpdateInstallError(self._install_message) from exc

            self._install_state = "installing"
            version_label = f"v{self._target_version}" if self._target_version else "update"
            self._install_message = (
                f"Installing {version_label}... Genshin Companion will restart automatically."
            )
            loop = asyncio.get_running_loop()
            loop.call_later(0.4, self._shutdown_trigger)
            return self.get_install_status()
