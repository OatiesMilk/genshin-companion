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

CURATED_TEYVAT_PINS: tuple[dict[str, Any], ...] = (
    # Mondstadt
    {
        "title": "Mondstadt Teleport Waypoint",
        "category": "waypoint",
        "region": "Mondstadt",
        "x": 2043.9,
        "y": -25.6,
        "notes": "Main city gate waypoint near Katheryne.",
    },
    {
        "title": "Windrise Anemoculus",
        "category": "oculus",
        "region": "Mondstadt",
        "x": 2178.4,
        "y": -149.2,
        "notes": "High canopy branch above the Statue of The Seven.",
    },
    {
        "title": "Cecilia Garden Domain",
        "category": "domain",
        "region": "Mondstadt",
        "x": 1767.0,
        "y": 329.3,
        "notes": "Weapon ascension materials (Wolvendom).",
    },
    # Liyue
    {
        "title": "Liyue Harbor Waypoint",
        "category": "waypoint",
        "region": "Liyue",
        "x": 1653.9,
        "y": -821.9,
        "notes": "Southern harbor terrace near crafting bench.",
    },
    {
        "title": "Guyun Stone Forest Geo Hypostasis",
        "category": "boss",
        "region": "Liyue",
        "x": 2036.5,
        "y": -797.2,
        "notes": "Drops Basalt Pillar for Geo characters.",
    },
    {
        "title": "Jueyun Karst Cor Lapis Cluster",
        "category": "specialty",
        "region": "Liyue",
        "x": 1233.9,
        "y": -127.3,
        "notes": "Cliffside ore outcrop along Mt. Hulao trail.",
    },
    # Inazuma
    {
        "title": "Narukami Shrine Waypoint",
        "category": "waypoint",
        "region": "Inazuma",
        "x": 3093.9,
        "y": -1656.0,
        "notes": "Sacred Sakura summit teleport.",
    },
    {
        "title": "Chinju Forest Electroculus",
        "category": "oculus",
        "region": "Inazuma",
        "x": 2862.2,
        "y": -2038.4,
        "notes": "Perched near torii gate ridge.",
    },
    {
        "title": "Momiji-Dyed Court",
        "category": "domain",
        "region": "Inazuma",
        "x": 2509.2,
        "y": -2096.6,
        "notes": "Emblem of Severed Fate / Shimenawa artifact domain.",
    },
    # Sumeru
    {
        "title": "Sumeru City Waypoint",
        "category": "waypoint",
        "region": "Sumeru",
        "x": 562.8,
        "y": -1218.7,
        "notes": "Upper Akademiya promenade.",
    },
    {
        "title": "Lokapala Jungle Luxurious Chest",
        "category": "chest",
        "region": "Sumeru",
        "x": 852.7,
        "y": -1305.6,
        "notes": "Unlocked after clearing ruin mechanisms.",
    },
    {
        "title": "Jadeplume Terrorshroom",
        "category": "boss",
        "region": "Sumeru",
        "x": 397.4,
        "y": -852.2,
        "notes": "Vissudha Field cave arena.",
    },
    # Fontaine
    {
        "title": "Court of Fontaine Waypoint",
        "category": "waypoint",
        "region": "Fontaine",
        "x": 169.5,
        "y": 649.5,
        "notes": "Palais Mermonia central plaza.",
    },
    {
        "title": "Denouement of Sin Domain",
        "category": "domain",
        "region": "Fontaine",
        "x": 400.0,
        "y": 540.0,
        "notes": "Marechaussee Hunter / Golden Troupe domain.",
    },
    # Natlan
    {
        "title": "Stadium of the Sacred Flame",
        "category": "waypoint",
        "region": "Natlan",
        "x": -1555.5,
        "y": -1429.8,
        "notes": "Central Natlan arena waypoint.",
    },
    {
        "title": "Toyac Springs Pyroculus",
        "category": "oculus",
        "region": "Natlan",
        "x": -1229.3,
        "y": -1737.7,
        "notes": "Hovering above thermal spring arch.",
    },
    # Snezhnaya / Nod-Krai
    {
        "title": "Nod-Krai Northern Waypoint",
        "category": "waypoint",
        "region": "Snezhnaya",
        "x": -598.8,
        "y": 2467.2,
        "notes": "Northern Snezhnaya / Nod-Krai frontier waypoint.",
    },
)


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
    """Seed curated initial Teyvat exploration pins exactly once on a fresh DB."""
    async with conn.execute(
        "SELECT value FROM app_meta WHERE key = ?",
        (SEED_META_KEY,),
    ) as cursor:
        row = await cursor.fetchone()
    if row is not None and row["value"] == "1":
        return

    now_iso = _utc_now_iso()
    await conn.executemany(
        """
        INSERT INTO map_pins (
            title, category, region, x, y, notes,
            collected, is_custom, route_order, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 0, 0, NULL, ?, ?)
        """,
        [
            (
                pin["title"],
                pin["category"],
                pin["region"],
                float(pin["x"]),
                float(pin["y"]),
                pin["notes"],
                now_iso,
                now_iso,
            )
            for pin in CURATED_TEYVAT_PINS
        ],
    )
    await conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)",
        (SEED_META_KEY, "1"),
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
