from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

import genshin

from app.config import LIVE_MIN_CACHE_TTL_SECONDS, Settings
from app.schemas.notes import ExpeditionInfo, NotesResponse

logger = logging.getLogger(__name__)

RESIN_SECONDS_PER_POINT = 480
_AVATAR_PREFIXES = (
    "UI_AvatarIcon_Side_",
    "UI_AvatarIcon_",
)
_HEX_HASH_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_SLUG_SAFE_RE = re.compile(r"^[A-Za-z][A-Za-z_ -]{1,28}$")


class HoyolabError(Exception):
    """Base error for HoYoLAB notes retrieval."""


class HoyolabConfigError(HoyolabError):
    """Raised when live mode lacks required HoYoLAB cookies and no cache exists."""


class HoyolabUpstreamError(HoyolabError):
    """Raised when live HoYoLAB request fails and no cache exists."""


def _is_valid_character_label(label: str | None) -> bool:
    if not label:
        return False
    cleaned = label.strip()
    if not cleaned or _HEX_HASH_RE.match(cleaned):
        return False
    return bool(_SLUG_SAFE_RE.match(cleaned))


def _extract_character_name_from_icon(icon_url: str | None, index: int) -> str:
    if icon_url:
        try:
            path = urlparse(icon_url).path or icon_url
            stem = PurePosixPath(path).stem
            for prefix in _AVATAR_PREFIXES:
                if stem.startswith(prefix):
                    stem = stem[len(prefix) :]
                    break
            stem = stem.strip("_ -")
            if _is_valid_character_label(stem):
                if stem in ("PlayerBoy", "PlayerGirl"):
                    return "Traveler"
                return stem.replace("_", " ")
        except Exception:
            pass
    return f"Expedition #{index}"


def _to_seconds(value: Any, now: datetime) -> int | None:
    if value is None:
        return None
    if isinstance(value, timedelta):
        return max(0, int(value.total_seconds()))
    if isinstance(value, datetime):
        target = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return max(0, int((target - now).total_seconds()))
    if isinstance(value, (int, float)):
        return max(0, int(value))
    return None


def _default_mock_anchor(now: datetime) -> NotesResponse:
    return NotesResponse(
        current_resin=142,
        max_resin=200,
        resin_recovery_seconds=(200 - 142) * RESIN_SECONDS_PER_POINT,
        completed_commissions=3,
        max_commissions=4,
        claimed_commission_reward=False,
        realm_currency=1680,
        max_realm_currency=2400,
        parametric_transformer_ready=False,
        parametric_transformer_recovery_seconds=175320,
        expeditions=[
            ExpeditionInfo(
                character_name="Fischl",
                icon=None,
                status="Ongoing",
                remaining_seconds=14400,
            ),
            ExpeditionInfo(
                character_name="Bennett",
                icon=None,
                status="Finished",
                remaining_seconds=0,
            ),
            ExpeditionInfo(
                character_name="Yelan",
                icon=None,
                status="Ongoing",
                remaining_seconds=28800,
            ),
            ExpeditionInfo(
                character_name="Nahida",
                icon=None,
                status="Ongoing",
                remaining_seconds=7200,
            ),
        ],
        fetched_at=now,
        is_mock=True,
        stale=False,
    )


def _advance_mock_snapshot(
    anchor: NotesResponse,
    anchor_time: datetime,
    now: datetime,
) -> NotesResponse:
    elapsed = max(0, int((now - anchor_time).total_seconds()))

    if anchor.current_resin >= anchor.max_resin or anchor.resin_recovery_seconds == 0:
        current_resin = anchor.current_resin
        resin_recovery_seconds = 0
    else:
        effective_recovery = max(0, anchor.resin_recovery_seconds - elapsed)
        if effective_recovery == 0:
            current_resin = anchor.max_resin
            resin_recovery_seconds = 0
        else:
            missing_resin = math.ceil(effective_recovery / RESIN_SECONDS_PER_POINT)
            current_resin = max(
                anchor.current_resin,
                min(anchor.max_resin, anchor.max_resin - missing_resin),
            )
            resin_recovery_seconds = effective_recovery

    if anchor.parametric_transformer_ready or anchor.parametric_transformer_recovery_seconds == 0:
        trans_ready = True
        trans_seconds = 0
    else:
        trans_seconds = max(0, anchor.parametric_transformer_recovery_seconds - elapsed)
        trans_ready = trans_seconds == 0

    expeditions: list[ExpeditionInfo] = []
    for exp in anchor.expeditions:
        if exp.status == "Finished" or exp.remaining_seconds == 0:
            expeditions.append(
                ExpeditionInfo(
                    character_name=exp.character_name,
                    icon=exp.icon,
                    status="Finished",
                    remaining_seconds=0,
                )
            )
        else:
            rem = max(0, exp.remaining_seconds - elapsed)
            expeditions.append(
                ExpeditionInfo(
                    character_name=exp.character_name,
                    icon=exp.icon,
                    status="Finished" if rem == 0 else "Ongoing",
                    remaining_seconds=rem,
                )
            )

    return NotesResponse(
        current_resin=current_resin,
        max_resin=anchor.max_resin,
        resin_recovery_seconds=resin_recovery_seconds,
        completed_commissions=anchor.completed_commissions,
        max_commissions=anchor.max_commissions,
        claimed_commission_reward=anchor.claimed_commission_reward,
        realm_currency=anchor.realm_currency,
        max_realm_currency=anchor.max_realm_currency,
        parametric_transformer_ready=trans_ready,
        parametric_transformer_recovery_seconds=trans_seconds,
        expeditions=expeditions,
        fetched_at=now,
        is_mock=True,
        stale=False,
    )


class HoyolabService:
    """Manages Real-Time Notes with polite server-side caching and mock continuity."""

    def __init__(
        self,
        settings: Settings,
        *,
        client_factory: Callable[..., Any] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory or self._default_client_factory
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = asyncio.Lock()

        self._cached_notes: NotesResponse | None = None
        self._cached_at: datetime | None = None
        self._last_attempt_at: datetime | None = None
        self._resolved_uid: int | None = settings.GENSHIN_UID

        now = self._clock()
        self._mock_anchor_time: datetime = now
        self._mock_anchor: NotesResponse = _default_mock_anchor(now)

    @staticmethod
    def _default_client_factory(cookies: dict[str, str]) -> Any:
        return genshin.Client(cookies, game=genshin.Game.GENSHIN)

    def seed_mock_notes(
        self,
        snapshot: NotesResponse | None = None,
        anchor_time: datetime | None = None,
    ) -> None:
        """Reset or seed the mock baseline (primarily for deterministic tests)."""
        now = anchor_time or self._clock()
        self._mock_anchor_time = now
        self._mock_anchor = snapshot if snapshot is not None else _default_mock_anchor(now)

    async def get_notes(self, refresh: bool = False) -> tuple[NotesResponse, bool]:
        """Return (NotesResponse, did_refresh_upstream_or_mock)."""
        if self._settings.MOCK_MODE:
            now = self._clock()
            snapshot = _advance_mock_snapshot(
                self._mock_anchor,
                self._mock_anchor_time,
                now,
            )
            if refresh:
                self._mock_anchor = snapshot
                self._mock_anchor_time = now
            return snapshot, refresh

        return await self._get_live_notes(refresh=refresh)

    async def _get_live_notes(self, refresh: bool) -> tuple[NotesResponse, bool]:
        ttl = self._settings.effective_cache_ttl_seconds
        min_refresh_interval = LIVE_MIN_CACHE_TTL_SECONDS

        async with self._lock:
            now = self._clock()
            if self._cached_notes is not None and self._cached_at is not None:
                cache_age = max(0.0, (now - self._cached_at).total_seconds())
                if not refresh and cache_age < ttl:
                    return self._cached_notes, False
                if refresh and cache_age < min_refresh_interval:
                    return self._cached_notes, False

            if self._last_attempt_at is not None:
                since_attempt = max(0.0, (now - self._last_attempt_at).total_seconds())
                if since_attempt < min_refresh_interval:
                    if self._cached_notes is not None:
                        return self._cached_notes.model_copy(update={"stale": True}), False
                    raise HoyolabUpstreamError(
                        "HoYoLAB Real-Time Notes fetch is cooling down after a recent failure."
                    )

            if not self._settings.has_valid_cookie_pair():
                if self._cached_notes is not None:
                    return self._cached_notes.model_copy(update={"stale": True}), False
                raise HoyolabConfigError(
                    "HoYoLAB cookies are not configured. Set MOCK_MODE=true or configure .env."
                )

            self._last_attempt_at = now
            try:
                notes = await self._fetch_from_hoyolab(now)
            except Exception as exc:
                sanitized = self._settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("HoYoLAB notes fetch failed: %s", sanitized)
                if self._cached_notes is not None:
                    return self._cached_notes.model_copy(update={"stale": True}), False
                raise HoyolabUpstreamError("Unable to fetch HoYoLAB Real-Time Notes.") from exc

            self._cached_notes = notes
            self._cached_at = now
            return notes, True

    async def _fetch_from_hoyolab(self, now: datetime) -> NotesResponse:
        cookies = self._settings.get_hoyolab_cookies()
        client = self._client_factory(cookies)

        uid = self._resolved_uid
        if uid is None:
            accounts = await client.get_game_accounts()
            uid = self._select_genshin_uid(accounts)
            self._resolved_uid = uid

        raw_notes = await client.get_genshin_notes(uid, autoauth=False)
        return self._map_genshin_notes(raw_notes, now)

    @staticmethod
    def _select_genshin_uid(accounts: Any) -> int:
        if not accounts:
            raise HoyolabUpstreamError("No HoYoLAB game accounts found.")

        for account in accounts:
            game_biz = str(getattr(account, "game_biz", "")).lower()
            if "hk4e" in game_biz or "genshin" in game_biz:
                uid = getattr(account, "uid", None)
                if uid is not None:
                    return int(uid)

        first_uid = getattr(accounts[0], "uid", None)
        if first_uid is None:
            raise HoyolabUpstreamError("Unable to resolve Genshin Impact UID.")
        return int(first_uid)

    @staticmethod
    def _map_genshin_notes(raw: Any, now: datetime) -> NotesResponse:
        current_resin = max(0, int(getattr(raw, "current_resin", 0)))
        max_resin = max(1, int(getattr(raw, "max_resin", 200)))

        resin_rec_sec = _to_seconds(
            getattr(raw, "remaining_resin_recovery_time", None),
            now,
        )
        if resin_rec_sec is None:
            resin_rec_sec = _to_seconds(getattr(raw, "resin_recovery_time", None), now) or 0
        if current_resin >= max_resin:
            resin_rec_sec = 0

        completed_commissions = max(
            0, min(4, int(getattr(raw, "completed_commissions", 0)))
        )
        max_commissions = max(1, int(getattr(raw, "max_commissions", 4)))
        claimed_commission_reward = bool(getattr(raw, "claimed_commission_reward", False))

        realm_currency = max(0, int(getattr(raw, "current_realm_currency", 0)))
        max_realm_currency = max(0, int(getattr(raw, "max_realm_currency", 2400)))

        trans_raw = getattr(raw, "remaining_transformer_recovery_time", None)
        trans_seconds = _to_seconds(trans_raw, now)
        if trans_seconds is None:
            fallback_trans = getattr(raw, "transformer_recovery_time", None)
            trans_seconds = _to_seconds(fallback_trans, now)
        if trans_seconds is None:
            trans_seconds = 0
        trans_ready = trans_seconds == 0

        expeditions: list[ExpeditionInfo] = []
        for idx, exp in enumerate(getattr(raw, "expeditions", []) or [], start=1):
            icon_raw = getattr(exp, "character_icon", None) or getattr(exp, "icon", None)
            icon = str(icon_raw) if icon_raw else None

            char_obj = getattr(exp, "character", None)
            char_name_raw = getattr(exp, "character_name", None) or getattr(char_obj, "name", None)
            if _is_valid_character_label(str(char_name_raw) if char_name_raw else None):
                char_name = str(char_name_raw).strip()
            else:
                char_name = _extract_character_name_from_icon(icon, idx)

            rem_seconds = _to_seconds(getattr(exp, "remaining_time", None), now)
            if rem_seconds is None:
                rem_seconds = _to_seconds(getattr(exp, "remaining_seconds", None), now) or 0

            raw_status = str(getattr(exp, "status", "Ongoing"))
            if raw_status.lower() == "finished" or rem_seconds == 0:
                status = "Finished"
                rem_seconds = 0
            else:
                status = "Ongoing"

            expeditions.append(
                ExpeditionInfo(
                    character_name=char_name,
                    icon=icon,
                    status=status,
                    remaining_seconds=rem_seconds,
                )
            )

        return NotesResponse(
            current_resin=current_resin,
            max_resin=max_resin,
            resin_recovery_seconds=resin_rec_sec,
            completed_commissions=completed_commissions,
            max_commissions=max_commissions,
            claimed_commission_reward=claimed_commission_reward,
            realm_currency=realm_currency,
            max_realm_currency=max_realm_currency,
            parametric_transformer_ready=trans_ready,
            parametric_transformer_recovery_seconds=trans_seconds,
            expeditions=expeditions,
            fetched_at=now,
            is_mock=False,
            stale=False,
        )
