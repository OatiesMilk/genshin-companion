from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import aiosqlite

from app.schemas.map import (
    MapPinCreate,
    MapPinResponse,
    MapPinUpdate,
    PinCategory,
)

SEED_META_KEY = "map_pins_seeded_v1"
STARTER_CLEANUP_META_KEY = "map_pins_starter_removed_v1"

CURATED_TEYVAT_PINS: tuple[dict[str, Any], ...] = ()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _row_to_pin(row: aiosqlite.Row) -> MapPinResponse:
    return MapPinResponse(
        id=row["id"],
        title=row["title"],
        category=row["category"],
        region=row["region"],
        x=float(row["x"]),
        y=float(row["y"]),
        notes=row["notes"],
        collected=bool(row["collected"]),
        is_custom=bool(row["is_custom"]),
        route_order=row["route_order"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


async def ensure_default_map_pins_seeded(conn: aiosqlite.Connection) -> None:
    """Ensure fresh DBs start pin-free and legacy starter pins (is_custom=0) are cleaned once."""
    async with conn.execute(
        "SELECT value FROM app_meta WHERE key = ?",
        (STARTER_CLEANUP_META_KEY,),
    ) as cursor:
        cleanup_row = await cursor.fetchone()
    if cleanup_row is not None and cleanup_row["value"] == "1":
        return

    await conn.execute("DELETE FROM map_pins WHERE is_custom = 0;")
    await conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
        (SEED_META_KEY, "1"),
    )
    await conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
        (STARTER_CLEANUP_META_KEY, "1"),
    )
    await conn.commit()


async def list_pins(
    conn: aiosqlite.Connection,
    *,
    category: PinCategory | None = None,
    collected: bool | None = None,
    region: str | None = None,
) -> list[MapPinResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if category is not None:
        clauses.append("category = ?")
        params.append(category)
    if collected is not None:
        clauses.append("collected = ?")
        params.append(1 if collected else 0)
    if region is not None and region.strip():
        clauses.append("LOWER(region) = LOWER(?)")
        params.append(region.strip())

    where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    query = (
        f"SELECT * FROM map_pins {where_sql}"
        "ORDER BY is_custom ASC, category ASC, id ASC"
    )
    async with conn.execute(query, params) as cursor:
        rows = await cursor.fetchall()
    return [_row_to_pin(row) for row in rows]


async def get_pin_by_id(
    conn: aiosqlite.Connection,
    pin_id: int,
) -> MapPinResponse | None:
    async with conn.execute(
        "SELECT * FROM map_pins WHERE id = ?",
        (pin_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return _row_to_pin(row) if row is not None else None


async def create_pin(
    conn: aiosqlite.Connection,
    payload: MapPinCreate,
) -> MapPinResponse:
    now_iso = _utc_now_iso()
    async with conn.execute(
        """
        INSERT INTO map_pins (
            title, category, region, x, y, notes,
            collected, is_custom, route_order, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload.title,
            payload.category,
            payload.region,
            float(payload.x),
            float(payload.y),
            payload.notes,
            1 if payload.collected else 0,
            1 if payload.is_custom else 0,
            payload.route_order,
            now_iso,
            now_iso,
        ),
    ) as cursor:
        pin_id = cursor.lastrowid
    await conn.commit()

    created = await get_pin_by_id(conn, int(pin_id))
    assert created is not None
    return created


async def update_pin(
    conn: aiosqlite.Connection,
    pin_id: int,
    payload: MapPinUpdate,
) -> MapPinResponse | None:
    existing = await get_pin_by_id(conn, pin_id)
    if existing is None:
        return None

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return existing

    column_values: dict[str, object] = {}
    for field_name, value in updates.items():
        if field_name == "collected":
            column_values["collected"] = 1 if value else 0
        elif field_name == "route_order":
            column_values["route_order"] = value  # None clears to SQL NULL
        elif field_name in ("x", "y"):
            column_values[field_name] = float(value)
        else:
            column_values[field_name] = value

    column_values["updated_at"] = _utc_now_iso()
    set_clause = ", ".join(f"{col} = ?" for col in column_values)
    params = [*column_values.values(), pin_id]

    await conn.execute(
        f"UPDATE map_pins SET {set_clause} WHERE id = ?",
        params,
    )
    await conn.commit()
    return await get_pin_by_id(conn, pin_id)


async def delete_pin(
    conn: aiosqlite.Connection,
    pin_id: int,
) -> bool:
    async with conn.execute(
        "DELETE FROM map_pins WHERE id = ?",
        (pin_id,),
    ) as cursor:
        deleted = cursor.rowcount > 0
    await conn.commit()
    return deleted
