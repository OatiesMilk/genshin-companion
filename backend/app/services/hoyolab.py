from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

import genshin

from app.config import (
    LIVE_MIN_CACHE_TTL_SECONDS,
    LIVE_MIN_ROSTER_CACHE_TTL_SECONDS,
    Settings,
)
from app.schemas.notes import ExpeditionInfo, NotesResponse
from app.schemas.planner import (
    DayOfWeek,
    PlannerRosterResponse,
    RosterCharacter,
    RosterSource,
    RosterWeapon,
    WeaponRosterResponse,
)
from app.services.ascension import is_domain_open_today, load_characters_full
from app.services.schedule import compute_server_schedule
from app.services.underground_floors import is_allowed_cdn_url
from app.services.weapon_ascension import get_weapon_by_name_or_slug, load_weapons_full

logger = logging.getLogger(__name__)

RESIN_SECONDS_PER_POINT = 480
_AVATAR_PREFIXES = (
    "UI_AvatarIcon_Side_",
    "UI_AvatarIcon_",
)
_HEX_HASH_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_SLUG_SAFE_RE = re.compile(r"^[A-Za-z][A-Za-z_ -]{1,28}$")

MOCK_OWNED_ROSTER_LEVELS: dict[str, int] = {
    "zhongli": 90,
    "raiden_shogun": 90,
    "furina": 80,
    "bennett": 80,
    "hu_tao": 80,
    "nahida": 80,
    "yelan": 70,
    "fischl": 70,
    "mavuika": 60,
    "xilonen": 50,
    "traveler": 40,
}


@dataclass(frozen=True)
class EquippedWeaponRecord:
    weapon_key: str
    current_level: int
    refinement: int
    equipped_by: str


@dataclass(frozen=True)
class _RosterSnapshot:
    owned_levels: dict[str, int]
    equipped_weapons: list[EquippedWeaponRecord]
    fetched_at: datetime
    roster_source: RosterSource
    stale: bool
    error: str | None = None


MOCK_EQUIPPED_WEAPONS: tuple[EquippedWeaponRecord, ...] = (
    EquippedWeaponRecord("splendor_of_tranquil_waters", 80, 1, "Furina"),
    EquippedWeaponRecord("staff_of_homa", 90, 1, "Zhongli"),
    EquippedWeaponRecord("the_catch", 90, 5, "Raiden Shogun"),
    EquippedWeaponRecord("favonius_sword", 80, 5, "Bennett"),
    EquippedWeaponRecord("favonius_sword", 50, 2, "Traveler"),
    EquippedWeaponRecord("dragons_bane", 80, 4, "Hu Tao"),
    EquippedWeaponRecord("a_thousand_floating_dreams", 80, 1, "Nahida"),
    EquippedWeaponRecord("aqua_simulacra", 70, 1, "Yelan"),
    EquippedWeaponRecord("the_stringless", 70, 3, "Fischl"),
    EquippedWeaponRecord("a_thousand_blazing_suns", 60, 1, "Mavuika"),
    EquippedWeaponRecord("peak_patrol_song", 50, 1, "Xilonen"),
)


def _extract_equipped_weapons(raw_chars: Any) -> list[EquippedWeaponRecord]:
    equipped: list[EquippedWeaponRecord] = []
    for ch in raw_chars or []:
        raw_char_name = str(getattr(ch, "name", "") or "").strip()
        if not raw_char_name:
            continue
        weapon = getattr(ch, "weapon", None)
        if weapon is None:
            continue
        weapon_name = str(getattr(weapon, "name", "") or "").strip()
        if not weapon_name:
            continue
        matched = get_weapon_by_name_or_slug(weapon_name)
        if matched is None:
            continue
        equipped_by = "Traveler" if raw_char_name.lower() in ("aether", "lumine") else raw_char_name
        level = max(1, min(90, int(getattr(weapon, "level", 1) or 1)))
        refinement = max(1, min(5, int(getattr(weapon, "refinement", 1) or 1)))
        equipped.append(
            EquippedWeaponRecord(
                weapon_key=matched.key,
                current_level=level,
                refinement=refinement,
                equipped_by=equipped_by,
            )
        )
    return equipped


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

        self._roster_lock = asyncio.Lock()
        self._roster_snapshot: _RosterSnapshot | None = None
        self._roster_cached_at: datetime | None = None
        self._roster_last_attempt_at: datetime | None = None
        self._credentials_generation: int = 0

        now = self._clock()
        self._mock_anchor_time: datetime = now
        self._mock_anchor: NotesResponse = _default_mock_anchor(now)

    @property
    def settings(self) -> Settings:
        return self._settings

    def update_settings(
        self,
        new_settings: Settings,
        *,
        clear_caches: bool = False,
    ) -> None:
        self._settings = new_settings
        self._resolved_uid = new_settings.GENSHIN_UID
        if clear_caches:
            self._credentials_generation += 1
            self._cached_notes = None
            self._cached_at = None
            self._last_attempt_at = None
            self._roster_snapshot = None
            self._roster_cached_at = None
            self._roster_last_attempt_at = None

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

            fetch_gen = self._credentials_generation
            fetch_settings = self._settings
            self._last_attempt_at = now
            try:
                notes = await self._fetch_from_hoyolab(now, fetch_settings, fetch_gen)
            except Exception as exc:
                if self._credentials_generation != fetch_gen:
                    raise HoyolabConfigError(
                        "HoYoLAB session changed while request was in flight."
                    ) from None
                sanitized = fetch_settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("HoYoLAB notes fetch failed: %s", sanitized)
                if self._cached_notes is not None:
                    return self._cached_notes.model_copy(update={"stale": True}), False
                raise HoyolabUpstreamError("Unable to fetch HoYoLAB Real-Time Notes.") from exc

            if self._credentials_generation != fetch_gen:
                raise HoyolabConfigError(
                    "HoYoLAB session changed while request was in flight."
                )

            self._cached_notes = notes
            self._cached_at = now
            return notes, True

    async def _fetch_from_hoyolab(
        self,
        now: datetime,
        fetch_settings: Settings,
        fetch_gen: int,
    ) -> NotesResponse:
        cookies = fetch_settings.get_hoyolab_cookies()
        client = self._client_factory(cookies)

        uid = self._resolved_uid
        if uid is None:
            accounts = await client.get_game_accounts()
            uid = self._select_genshin_uid(accounts)
            if self._credentials_generation == fetch_gen:
                self._resolved_uid = uid

        raw_notes = await client.get_genshin_notes(uid, autoauth=False)
        return self._map_genshin_notes(raw_notes, now)

    def _current_server_day(self, now: datetime) -> DayOfWeek:
        return compute_server_schedule(
            now=now,
            server_region=self._settings.resolved_server_region,
        ).server_day

    def _build_roster_response(
        self,
        owned_levels_by_name: dict[str, int],
        *,
        now: datetime,
        is_mock: bool,
        stale: bool,
        roster_source: RosterSource,
        error: str | None = None,
    ) -> PlannerRosterResponse:
        server_day = self._current_server_day(now)
        catalog = load_characters_full()
        roster_chars: list[RosterCharacter] = []
        owned_count = 0

        for char in catalog:
            name_lower = char.name.lower()
            if name_lower in owned_levels_by_name:
                owned = True
                level = max(1, min(90, int(owned_levels_by_name[name_lower])))
                owned_count += 1
            else:
                owned = False
                level = 1

            roster_chars.append(
                RosterCharacter(
                    key=char.key,
                    name=char.name,
                    element=char.element,
                    rarity=char.rarity,
                    weapon_type=char.weapon_type,
                    region=char.region,
                    owned=owned,
                    current_level=level,
                    talent_series=char.talent_series,
                    talent_domain=char.talent_domain,
                    open_days=char.open_days,
                    open_today=is_domain_open_today(char.open_days, server_day),
                    specialty_key=char.specialty_key,
                    specialty_name=char.specialty_name,
                    boss_drop_key=char.boss_drop_key,
                    boss_drop_name=char.boss_drop_name,
                    boss_key=char.boss_key,
                    boss_name=char.boss_name,
                    weekly_boss_key=char.weekly_boss_key,
                    weekly_boss_name=char.weekly_boss_name,
                    weekly_boss_domain=char.weekly_boss_domain,
                    gem_prefix=char.gem_prefix,
                    talent_books=char.talent_books,
                    mob_drop_series=char.mob_drop_series,
                )
            )

        roster_chars.sort(key=lambda c: (not c.owned, -c.current_level if c.owned else 0, c.name))
        return PlannerRosterResponse(
            characters=roster_chars,
            owned_count=owned_count,
            total_count=len(roster_chars),
            is_mock=is_mock,
            stale=stale,
            roster_source=roster_source,
            fetched_at=now,
            error=error,
        )

    def _build_weapon_roster_response(
        self,
        equipped_weapons: list[EquippedWeaponRecord],
        *,
        now: datetime,
        fetched_at: datetime,
        is_mock: bool,
        stale: bool,
        roster_source: RosterSource,
        error: str | None = None,
    ) -> WeaponRosterResponse:
        server_day = self._current_server_day(now)
        catalog = load_weapons_full()
        catalog_by_key = {w.key: w for w in catalog}
        weapons: list[RosterWeapon] = []
        equipped_keys: set[str] = set()

        for rec in equipped_weapons:
            cat = catalog_by_key.get(rec.weapon_key)
            if cat is None:
                continue
            equipped_keys.add(cat.key)
            weapons.append(
                RosterWeapon(
                    key=cat.key,
                    name=cat.name,
                    rarity=cat.rarity,
                    weapon_type=cat.weapon_type,
                    owned=True,
                    current_level=max(1, min(90, int(rec.current_level))),
                    refinement=max(1, min(5, int(rec.refinement))),
                    equipped_by=rec.equipped_by,
                    material_series=cat.material_series,
                    domain_name=cat.domain_name,
                    domain_region=cat.domain_region,
                    open_days=cat.open_days,
                    open_today=is_domain_open_today(cat.open_days, server_day),
                    domain_materials=cat.domain_materials,
                    elite_materials=cat.elite_materials,
                    common_materials=cat.common_materials,
                    substat=cat.substat,
                )
            )

        equipped_count = len(weapons)
        for cat in catalog:
            if cat.key in equipped_keys:
                continue
            weapons.append(
                RosterWeapon(
                    key=cat.key,
                    name=cat.name,
                    rarity=cat.rarity,
                    weapon_type=cat.weapon_type,
                    owned=False,
                    current_level=1,
                    refinement=1,
                    equipped_by=None,
                    material_series=cat.material_series,
                    domain_name=cat.domain_name,
                    domain_region=cat.domain_region,
                    open_days=cat.open_days,
                    open_today=is_domain_open_today(cat.open_days, server_day),
                    domain_materials=cat.domain_materials,
                    elite_materials=cat.elite_materials,
                    common_materials=cat.common_materials,
                    substat=cat.substat,
                )
            )

        weapons.sort(
            key=lambda w: (
                not w.owned,
                -w.current_level if w.owned else 0,
                -w.rarity,
                w.name,
                w.equipped_by or "",
            )
        )
        return WeaponRosterResponse(
            weapons=weapons,
            equipped_count=equipped_count,
            catalog_total_count=len(catalog),
            total_count=len(weapons),
            is_mock=is_mock,
            stale=stale,
            roster_source=roster_source,
            fetched_at=fetched_at,
            error=error,
        )

    async def get_roster(self, refresh: bool = False) -> PlannerRosterResponse:
        """Return player's character roster merged with full playable catalog."""
        if self._settings.MOCK_MODE:
            now = self._clock()
            catalog_by_key = {c.key: c.name.lower() for c in load_characters_full()}
            mock_levels = {
                catalog_by_key[k]: lvl
                for k, lvl in MOCK_OWNED_ROSTER_LEVELS.items()
                if k in catalog_by_key
            }
            return self._build_roster_response(
                mock_levels,
                now=now,
                is_mock=True,
                stale=False,
                roster_source="mock",
            )

        now = self._clock()
        snapshot = await self._get_live_roster_snapshot(refresh=refresh)
        resp = self._build_roster_response(
            snapshot.owned_levels,
            now=now,
            is_mock=False,
            stale=snapshot.stale,
            roster_source=snapshot.roster_source,
            error=snapshot.error,
        )
        return resp.model_copy(update={"fetched_at": snapshot.fetched_at})

    async def get_weapon_roster(self, refresh: bool = False) -> WeaponRosterResponse:
        """Return equipped weapons from shared HoYoLAB roster merged with 4★ & 5★ catalog."""
        if self._settings.MOCK_MODE:
            now = self._clock()
            return self._build_weapon_roster_response(
                list(MOCK_EQUIPPED_WEAPONS),
                now=now,
                fetched_at=now,
                is_mock=True,
                stale=False,
                roster_source="mock",
            )

        now = self._clock()
        snapshot = await self._get_live_roster_snapshot(refresh=refresh)
        return self._build_weapon_roster_response(
            snapshot.equipped_weapons,
            now=now,
            fetched_at=snapshot.fetched_at,
            is_mock=False,
            stale=snapshot.stale,
            roster_source=snapshot.roster_source,
            error=snapshot.error,
        )

    async def _get_live_roster_snapshot(self, refresh: bool) -> _RosterSnapshot:
        ttl = self._settings.effective_roster_cache_ttl_seconds
        min_refresh_interval = LIVE_MIN_ROSTER_CACHE_TTL_SECONDS

        async with self._roster_lock:
            now = self._clock()
            if self._roster_snapshot is not None and self._roster_cached_at is not None:
                cache_age = max(0.0, (now - self._roster_cached_at).total_seconds())
                if not refresh and cache_age < ttl:
                    return replace(
                        self._roster_snapshot,
                        stale=False,
                        roster_source="cache",
                        error=None,
                    )
                if refresh and cache_age < min_refresh_interval:
                    return replace(
                        self._roster_snapshot,
                        stale=False,
                        roster_source="cache",
                        error=None,
                    )

            if self._roster_last_attempt_at is not None:
                since_attempt = max(0.0, (now - self._roster_last_attempt_at).total_seconds())
                if since_attempt < min_refresh_interval:
                    cooldown_msg = "HoYoLAB roster fetch is cooling down after a recent failure."
                    if self._roster_snapshot is not None:
                        return replace(
                            self._roster_snapshot,
                            stale=True,
                            roster_source="cache",
                            error=cooldown_msg,
                        )
                    return _RosterSnapshot(
                        owned_levels={},
                        equipped_weapons=[],
                        fetched_at=now,
                        roster_source="catalog_fallback",
                        stale=True,
                        error=cooldown_msg,
                    )

            if not self._settings.has_valid_cookie_pair():
                missing_msg = (
                    "HoYoLAB cookies are not configured. "
                    "Showing full catalog in Pre-Farm mode."
                )
                if self._roster_snapshot is not None:
                    return replace(
                        self._roster_snapshot,
                        stale=True,
                        roster_source="cache",
                        error=missing_msg,
                    )
                return _RosterSnapshot(
                    owned_levels={},
                    equipped_weapons=[],
                    fetched_at=now,
                    roster_source="catalog_fallback",
                    stale=True,
                    error=missing_msg,
                )

            fetch_gen = self._credentials_generation
            fetch_settings = self._settings
            self._roster_last_attempt_at = now
            try:
                owned_levels, equipped_weapons = await self._fetch_roster_from_hoyolab(
                    fetch_settings, fetch_gen
                )
            except Exception as exc:
                if self._credentials_generation != fetch_gen:
                    return _RosterSnapshot(
                        owned_levels={},
                        equipped_weapons=[],
                        fetched_at=now,
                        roster_source="catalog_fallback",
                        stale=True,
                        error="HoYoLAB session changed while request was in flight.",
                    )
                sanitized = fetch_settings.sanitize_text(f"{type(exc).__name__}: {exc}")
                logger.warning("HoYoLAB roster fetch failed: %s", sanitized)
                err_msg = "Unable to fetch HoYoLAB character roster right now."
                if self._roster_snapshot is not None:
                    return replace(
                        self._roster_snapshot,
                        stale=True,
                        roster_source="cache",
                        error=err_msg,
                    )
                return _RosterSnapshot(
                    owned_levels={},
                    equipped_weapons=[],
                    fetched_at=now,
                    roster_source="catalog_fallback",
                    stale=True,
                    error=err_msg,
                )

            if self._credentials_generation != fetch_gen:
                return _RosterSnapshot(
                    owned_levels={},
                    equipped_weapons=[],
                    fetched_at=now,
                    roster_source="catalog_fallback",
                    stale=True,
                    error="HoYoLAB session changed while request was in flight.",
                )

            snapshot = _RosterSnapshot(
                owned_levels=owned_levels,
                equipped_weapons=equipped_weapons,
                fetched_at=now,
                roster_source="hoyolab",
                stale=False,
                error=None,
            )
            self._roster_snapshot = snapshot
            self._roster_cached_at = now
            return snapshot

    async def _fetch_roster_from_hoyolab(
        self,
        fetch_settings: Settings,
        fetch_gen: int,
    ) -> tuple[dict[str, int], list[EquippedWeaponRecord]]:
        cookies = fetch_settings.get_hoyolab_cookies()
        client = self._client_factory(cookies)

        uid = self._resolved_uid
        if uid is None:
            accounts = await client.get_game_accounts()
            uid = self._select_genshin_uid(accounts)
            if self._credentials_generation == fetch_gen:
                self._resolved_uid = uid

        raw_chars = await client.get_genshin_characters(uid)
        owned_levels: dict[str, int] = {}
        for ch in raw_chars or []:
            raw_name = str(getattr(ch, "name", "") or "").strip()
            if not raw_name:
                continue
            norm_name = "traveler" if raw_name.lower() in ("aether", "lumine") else raw_name.lower()
            lvl = max(1, min(90, int(getattr(ch, "level", 1) or 1)))
            owned_levels[norm_name] = max(owned_levels.get(norm_name, 0), lvl)
        equipped_weapons = _extract_equipped_weapons(raw_chars)
        return owned_levels, equipped_weapons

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
            raw_icon_str = str(icon_raw).strip() if icon_raw else None
            icon = (
                raw_icon_str
                if (raw_icon_str and is_allowed_cdn_url(raw_icon_str))
                else None
            )

            char_obj = getattr(exp, "character", None)
            char_name_raw = getattr(exp, "character_name", None) or getattr(char_obj, "name", None)
            if _is_valid_character_label(str(char_name_raw) if char_name_raw else None):
                char_name = str(char_name_raw).strip()
            else:
                char_name = _extract_character_name_from_icon(raw_icon_str, idx)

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
