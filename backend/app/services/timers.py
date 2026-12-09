from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import aiosqlite

from app.config import DATA_DIR
from app.schemas.timers import TimerCreate, TimerPreset, TimerResponse


def _row_to_timer(row: aiosqlite.Row) -> TimerResponse:
    keys = row.keys()
    return TimerResponse(
        id=row["id"],
        label=row["label"],
        category=row["category"],
        duration_seconds=row["duration_seconds"],
        started_at=datetime.fromisoformat(row["started_at"]),
        expires_at=datetime.fromisoformat(row["expires_at"]),
        material_key=row["material_key"] if "material_key" in keys else None,
        harvested_count=int(row["harvested_count"]) if "harvested_count" in keys else 1,
    )


@lru_cache(maxsize=4)
def load_timer_presets(data_dir: Path = DATA_DIR) -> list[TimerPreset]:
    path = data_dir / "timer_presets.json"
    if not path.exists():
        raise FileNotFoundError(f"Required static dataset file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path}")
    return [TimerPreset.model_validate(item) for item in data]


async def list_timers(
    conn: aiosqlite.Connection,
    *,
    now: datetime | None = None,
) -> list[TimerResponse]:
    from app.services.material_spawns import reconcile_all_grouped_timers

    await reconcile_all_grouped_timers(conn, now=now)
    async with conn.execute(
        "SELECT * FROM respawn_timers ORDER BY expires_at ASC, id ASC"
    ) as cursor:
        rows = await cursor.fetchall()
    return [_row_to_timer(row) for row in rows]


async def get_timer_by_id(
    conn: aiosqlite.Connection,
    timer_id: int,
) -> TimerResponse | None:
    async with conn.execute(
        "SELECT * FROM respawn_timers WHERE id = ?",
        (timer_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return _row_to_timer(row) if row is not None else None


async def create_timer(
    conn: aiosqlite.Connection,
    payload: TimerCreate,
) -> TimerResponse:
    assert payload.duration_seconds is not None
    now = datetime.now(UTC)
    expires = now + timedelta(seconds=payload.duration_seconds)
    started_iso = now.isoformat().replace("+00:00", "Z")
    expires_iso = expires.isoformat().replace("+00:00", "Z")

    async with conn.execute(
        """
        INSERT INTO respawn_timers (
            label, category, duration_seconds, started_at, expires_at
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            payload.label,
            payload.category,
            payload.duration_seconds,
            started_iso,
            expires_iso,
        ),
    ) as cursor:
        timer_id = cursor.lastrowid
    await conn.commit()

    created = await get_timer_by_id(conn, int(timer_id))
    assert created is not None
    return created


async def delete_timer(
    conn: aiosqlite.Connection,
    timer_id: int,
) -> bool:
    async with conn.execute(
        "DELETE FROM respawn_timers WHERE id = ?",
        (timer_id,),
    ) as cursor:
        deleted = cursor.rowcount > 0
    await conn.commit()
    return deleted
