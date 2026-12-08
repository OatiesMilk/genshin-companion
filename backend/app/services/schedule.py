from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from app.config import DATA_DIR
from app.schemas.planner import (
    CatalogCharacter,
    CatalogWeapon,
    DayOfWeek,
    DomainScheduleItem,
    PlannerCatalogResponse,
)

ASIA_TZ = timezone(timedelta(hours=8))

SERVER_TIMEZONES: dict[str, tuple[timezone, str]] = {
    "asia": (timezone(timedelta(hours=8)), "UTC+8"),
    "tw_hk_mo": (timezone(timedelta(hours=8)), "UTC+8"),
    "europe": (timezone(timedelta(hours=1)), "UTC+1"),
    "america": (timezone(timedelta(hours=-5)), "UTC-5"),
}

DAY_NAMES: tuple[DayOfWeek, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


@dataclass(frozen=True)
class ServerScheduleInfo:
    server_timezone: str
    server_time: datetime
    server_day: DayOfWeek
    is_sunday_all_open: bool
    next_daily_reset_at: datetime
    next_weekly_reset_at: datetime
    daily_reset_in_seconds: int
    weekly_reset_in_seconds: int


def compute_server_schedule(
    now: datetime | None = None,
    server_region: str = "asia",
) -> ServerScheduleInfo:
    """Compute server day and 04:00 daily/weekly reset countdowns for the player's server."""
    if now is None:
        utc_now = datetime.now(UTC)
    elif now.tzinfo is None:
        utc_now = now.replace(tzinfo=UTC)
    else:
        utc_now = now.astimezone(UTC)

    region_key = server_region.strip().lower().replace("-", "_").replace("/", "_")
    server_tz, tz_label = SERVER_TIMEZONES.get(region_key, SERVER_TIMEZONES["asia"])

    server_now = utc_now.astimezone(server_tz)
    shifted = server_now - timedelta(hours=4)
    server_day: DayOfWeek = DAY_NAMES[shifted.weekday()]
    is_sunday_all_open = server_day == "Sunday"

    candidate_daily = server_now.replace(hour=4, minute=0, second=0, microsecond=0)
    if server_now >= candidate_daily:
        next_daily = candidate_daily + timedelta(days=1)
    else:
        next_daily = candidate_daily
    next_daily_utc = next_daily.astimezone(UTC)

    days_ahead = (0 - server_now.weekday()) % 7
    candidate_weekly = (server_now + timedelta(days=days_ahead)).replace(
        hour=4, minute=0, second=0, microsecond=0
    )
    if candidate_weekly <= server_now:
        candidate_weekly += timedelta(days=7)
    next_weekly_utc = candidate_weekly.astimezone(UTC)

    daily_seconds = max(0, int((next_daily_utc - utc_now).total_seconds()))
    weekly_seconds = max(0, int((next_weekly_utc - utc_now).total_seconds()))

    return ServerScheduleInfo(
        server_timezone=tz_label,
        server_time=server_now,
        server_day=server_day,
        is_sunday_all_open=is_sunday_all_open,
        next_daily_reset_at=next_daily_utc,
        next_weekly_reset_at=next_weekly_utc,
        daily_reset_in_seconds=daily_seconds,
        weekly_reset_in_seconds=weekly_seconds,
    )


def _read_json_list(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Required static dataset file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path}")
    return data


@lru_cache(maxsize=4)
def load_domains(data_dir: Path = DATA_DIR) -> list[DomainScheduleItem]:
    raw = _read_json_list(data_dir / "domains.json")
    return [DomainScheduleItem.model_validate(item) for item in raw]


@lru_cache(maxsize=4)
def load_characters(data_dir: Path = DATA_DIR) -> list[CatalogCharacter]:
    raw = _read_json_list(data_dir / "characters.json")
    return [CatalogCharacter.model_validate(item) for item in raw]


@lru_cache(maxsize=4)
def load_weapons(data_dir: Path = DATA_DIR) -> list[CatalogWeapon]:
    raw = _read_json_list(data_dir / "weapons.json")
    return [CatalogWeapon.model_validate(item) for item in raw]


def get_catalog(data_dir: Path = DATA_DIR) -> PlannerCatalogResponse:
    return PlannerCatalogResponse(
        characters=load_characters(data_dir),
        weapons=load_weapons(data_dir),
        domains=load_domains(data_dir),
    )


def get_open_domains(
    server_day: DayOfWeek,
    data_dir: Path = DATA_DIR,
) -> list[DomainScheduleItem]:
    domains = load_domains(data_dir)
    if server_day == "Sunday":
        return list(domains)
    return [domain for domain in domains if server_day in domain.schedule_days]
