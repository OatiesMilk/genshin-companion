from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from app.services.schedule import (
    compute_server_schedule,
    get_catalog,
    get_open_domains,
    load_domains,
)
from app.services.timers import load_timer_presets

ASIA_TZ = timezone(timedelta(hours=8))


def test_server_day_0400_boundary_monday_rollover() -> None:
    # Monday 03:59:59 UTC+8 -> still Sunday server day
    before_reset = datetime(2026, 12, 7, 3, 59, 59, tzinfo=ASIA_TZ).astimezone(UTC)
    sched_before = compute_server_schedule(before_reset)
    assert sched_before.server_day == "Sunday"
    assert sched_before.is_sunday_all_open is True
    assert sched_before.daily_reset_in_seconds == 1
    assert sched_before.weekly_reset_in_seconds == 1
    assert sched_before.next_daily_reset_at == datetime(2026, 12, 6, 20, 0, 0, tzinfo=UTC)
    assert sched_before.next_weekly_reset_at == datetime(2026, 12, 6, 20, 0, 0, tzinfo=UTC)

    # Monday 04:00:00 UTC+8 -> Monday server day, next weekly reset is 7 days later
    at_reset = datetime(2026, 12, 7, 4, 0, 0, tzinfo=ASIA_TZ).astimezone(UTC)
    sched_at = compute_server_schedule(at_reset)
    assert sched_at.server_day == "Monday"
    assert sched_at.is_sunday_all_open is False
    assert sched_at.daily_reset_in_seconds == 86400
    assert sched_at.weekly_reset_in_seconds == 7 * 86400
    assert sched_at.next_daily_reset_at == datetime(2026, 12, 7, 20, 0, 0, tzinfo=UTC)
    assert sched_at.next_weekly_reset_at == datetime(2026, 12, 13, 20, 0, 0, tzinfo=UTC)


def test_server_schedule_matches_spec_example() -> None:
    # SPEC §4.3: 2026-12-08T18:38:00+08:00 (2026-12-08T10:38:00Z)
    instant = datetime(2026, 12, 8, 10, 38, 0, tzinfo=UTC)
    sched = compute_server_schedule(instant)
    assert sched.server_day == "Tuesday"
    assert sched.is_sunday_all_open is False
    assert sched.next_daily_reset_at == datetime(2026, 12, 8, 20, 0, 0, tzinfo=UTC)
    assert sched.next_weekly_reset_at == datetime(2026, 12, 13, 20, 0, 0, tzinfo=UTC)
    assert sched.daily_reset_in_seconds == 33720
    assert sched.weekly_reset_in_seconds == 465720


def test_open_domains_sunday_all_open_and_weekday_filtering() -> None:
    all_domains = load_domains()
    assert len(all_domains) >= 36

    sunday_open = get_open_domains("Sunday")
    assert len(sunday_open) == len(all_domains)

    monday_open = get_open_domains("Monday")
    tuesday_open = get_open_domains("Tuesday")
    wednesday_open = get_open_domains("Wednesday")

    assert all("Monday" in d.schedule_days for d in monday_open)
    assert all("Tuesday" in d.schedule_days for d in tuesday_open)
    assert all("Wednesday" in d.schedule_days for d in wednesday_open)
    assert len(monday_open) + len(tuesday_open) + len(wednesday_open) == len(all_domains)


def test_static_datasets_referential_integrity() -> None:
    catalog = get_catalog()
    presets = load_timer_presets()

    assert len(catalog.characters) >= 14
    assert len(catalog.weapons) >= 12
    assert len(catalog.domains) >= 36
    assert len(presets) >= 12

    domain_by_name = {}
    for domain in catalog.domains:
        domain_by_name.setdefault(domain.domain_name, []).append(domain)

    for char in catalog.characters:
        matching = [
            d
            for d in domain_by_name.get(char.domain_name, [])
            if d.category == "talent" and d.series_name == char.talent_series
        ]
        assert matching, f"Missing domain match for character {char.name}"
        assert set(char.open_days) == set(matching[0].schedule_days)

    for weapon in catalog.weapons:
        matching = [
            d
            for d in domain_by_name.get(weapon.domain_name, [])
            if d.category == "weapon" and d.series_name == weapon.material_series
        ]
        assert matching, f"Missing domain match for weapon {weapon.name}"
        assert set(weapon.open_days) == set(matching[0].schedule_days)
