from __future__ import annotations

import asyncio
from pathlib import Path
from weakref import WeakKeyDictionary

import aiosqlite
from fastapi import Request

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS farming_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_type TEXT NOT NULL CHECK (goal_type IN ('character', 'weapon')),
    target_name TEXT NOT NULL,
    material_name TEXT NOT NULL,
    domain_name TEXT NOT NULL,
    open_days TEXT NOT NULL,
    current_count INTEGER NOT NULL DEFAULT 0 CHECK (current_count >= 0),
    target_count INTEGER NOT NULL DEFAULT 1 CHECK (target_count >= 1),
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    priority INTEGER NOT NULL DEFAULT 1 CHECK (priority BETWEEN 1 AND 5),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS respawn_timers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('local_specialty', 'world_boss', 'custom')),
    duration_seconds INTEGER NOT NULL CHECK (duration_seconds >= 1),
    started_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    material_key TEXT,
    harvested_count INTEGER NOT NULL DEFAULT 1 CHECK (harvested_count >= 1)
);

CREATE TABLE IF NOT EXISTS scanned_artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_name TEXT NOT NULL,
    set_key TEXT NOT NULL,
    slot TEXT NOT NULL CHECK (slot IN ('flower', 'plume', 'sands', 'goblet', 'circlet')),
    slot_label TEXT NOT NULL,
    rarity INTEGER NOT NULL DEFAULT 5 CHECK (rarity BETWEEN 1 AND 5),
    level INTEGER NOT NULL DEFAULT 0 CHECK (level BETWEEN 0 AND 20),
    main_stat_key TEXT NOT NULL,
    main_stat_label TEXT NOT NULL,
    main_stat_value REAL NOT NULL,
    main_stat_is_percent INTEGER NOT NULL DEFAULT 1 CHECK (main_stat_is_percent IN (0, 1)),
    substats_json TEXT NOT NULL,
    cv REAL NOT NULL,
    rv_percent REAL NOT NULL,
    projected_min_cv REAL NOT NULL,
    projected_max_cv REAL NOT NULL,
    projected_avg_cv REAL NOT NULL,
    projected_min_rv REAL NOT NULL,
    projected_max_rv REAL NOT NULL,
    top_characters_json TEXT NOT NULL,
    source_mode TEXT NOT NULL DEFAULT 'ocr' CHECK (source_mode IN ('ocr', 'mock', 'fixture')),
    raw_ocr_text TEXT NOT NULL DEFAULT '',
    scanned_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scanned_artifacts_scanned_at
    ON scanned_artifacts (scanned_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS map_pins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL CHECK (
        category IN ('waypoint', 'oculus', 'chest', 'specialty', 'boss', 'domain', 'custom')
    ),
    region TEXT NOT NULL,
    x REAL NOT NULL CHECK (x BETWEEN -4096.0 AND 4096.0),
    y REAL NOT NULL CHECK (y BETWEEN -4096.0 AND 4096.0),
    notes TEXT NOT NULL DEFAULT '',
    collected INTEGER NOT NULL DEFAULT 0 CHECK (collected IN (0, 1)),
    is_custom INTEGER NOT NULL DEFAULT 1 CHECK (is_custom IN (0, 1)),
    route_order INTEGER CHECK (route_order IS NULL OR route_order >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_map_pins_category_collected
    ON map_pins (category, collected, id);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS character_builds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_key TEXT NOT NULL,
    character_name TEXT NOT NULL,
    element TEXT NOT NULL,
    is_prefarm INTEGER NOT NULL DEFAULT 0 CHECK (is_prefarm IN (0, 1)),
    current_level INTEGER NOT NULL DEFAULT 1 CHECK (current_level BETWEEN 1 AND 90),
    current_ascended INTEGER NOT NULL DEFAULT 0 CHECK (current_ascended IN (0, 1)),
    target_level INTEGER NOT NULL DEFAULT 90 CHECK (target_level BETWEEN 1 AND 90),
    normal_current INTEGER NOT NULL DEFAULT 1 CHECK (normal_current BETWEEN 1 AND 10),
    normal_target INTEGER NOT NULL DEFAULT 9 CHECK (normal_target BETWEEN 1 AND 10),
    skill_current INTEGER NOT NULL DEFAULT 1 CHECK (skill_current BETWEEN 1 AND 10),
    skill_target INTEGER NOT NULL DEFAULT 9 CHECK (skill_target BETWEEN 1 AND 10),
    burst_current INTEGER NOT NULL DEFAULT 1 CHECK (burst_current BETWEEN 1 AND 10),
    burst_target INTEGER NOT NULL DEFAULT 9 CHECK (burst_target BETWEEN 1 AND 10),
    progress_json TEXT NOT NULL DEFAULT '{}',
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_character_builds_completed_id
    ON character_builds (completed ASC, id ASC);

CREATE TABLE IF NOT EXISTS material_node_states (
    material_key TEXT NOT NULL,
    node_id TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    respawn_at TEXT NOT NULL,
    credited_builds_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (material_key, node_id)
);

CREATE INDEX IF NOT EXISTS idx_material_node_states_respawn
    ON material_node_states (material_key, respawn_at);

CREATE TABLE IF NOT EXISTS exploration_node_states (
    layer_key TEXT NOT NULL,
    node_id TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    map_key TEXT NOT NULL DEFAULT 'teyvat',
    PRIMARY KEY (layer_key, node_id)
);

CREATE TABLE IF NOT EXISTS weapon_builds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    weapon_key TEXT NOT NULL,
    weapon_name TEXT NOT NULL,
    weapon_type TEXT NOT NULL CHECK (
        weapon_type IN ('Sword', 'Claymore', 'Polearm', 'Catalyst', 'Bow')
    ),
    rarity INTEGER NOT NULL CHECK (rarity IN (4, 5)),
    is_prefarm INTEGER NOT NULL DEFAULT 0 CHECK (is_prefarm IN (0, 1)),
    equipped_by TEXT,
    refinement INTEGER NOT NULL DEFAULT 1 CHECK (refinement BETWEEN 1 AND 5),
    current_level INTEGER NOT NULL DEFAULT 1 CHECK (current_level BETWEEN 1 AND 90),
    current_ascended INTEGER NOT NULL DEFAULT 0 CHECK (current_ascended IN (0, 1)),
    target_level INTEGER NOT NULL DEFAULT 90 CHECK (target_level BETWEEN 1 AND 90),
    target_ascended INTEGER NOT NULL DEFAULT 0 CHECK (target_ascended IN (0, 1)),
    progress_json TEXT NOT NULL DEFAULT '{}',
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_weapon_builds_completed_id
    ON weapon_builds (completed ASC, id ASC);
"""


async def _migrate_respawn_timers(conn: aiosqlite.Connection) -> None:
    """Idempotently add M4 columns and index to pre-existing respawn_timers tables."""
    async with conn.execute("PRAGMA table_info(respawn_timers);") as cursor:
        rows = await cursor.fetchall()
    columns = {row[1] for row in rows}
    if "material_key" not in columns:
        await conn.execute("ALTER TABLE respawn_timers ADD COLUMN material_key TEXT;")
    if "harvested_count" not in columns:
        await conn.execute(
            "ALTER TABLE respawn_timers ADD COLUMN harvested_count "
            "INTEGER NOT NULL DEFAULT 1 CHECK (harvested_count >= 1);"
        )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_respawn_timers_material_key "
        "ON respawn_timers (material_key);"
    )


async def _migrate_material_node_states(conn: aiosqlite.Connection) -> None:
    """Idempotently add credited_builds_json column to pre-existing material_node_states tables."""
    async with conn.execute("PRAGMA table_info(material_node_states);") as cursor:
        rows = await cursor.fetchall()
    columns = {row[1] for row in rows}
    if "credited_builds_json" not in columns:
        await conn.execute(
            "ALTER TABLE material_node_states ADD COLUMN credited_builds_json "
            "TEXT NOT NULL DEFAULT '[]';"
        )


async def _migrate_weapon_builds(conn: aiosqlite.Connection) -> None:
    """Idempotently add M5 columns to pre-existing weapon_builds tables."""
    async with conn.execute("PRAGMA table_info(weapon_builds);") as cursor:
        rows = await cursor.fetchall()
    columns = {row[1] for row in rows}
    if not columns:
        return
    if "refinement" not in columns:
        await conn.execute(
            "ALTER TABLE weapon_builds ADD COLUMN refinement "
            "INTEGER NOT NULL DEFAULT 1 CHECK (refinement BETWEEN 1 AND 5);"
        )
    if "target_ascended" not in columns:
        await conn.execute(
            "ALTER TABLE weapon_builds ADD COLUMN target_ascended "
            "INTEGER NOT NULL DEFAULT 0 CHECK (target_ascended IN (0, 1));"
        )


async def _migrate_exploration_node_states(conn: aiosqlite.Connection) -> None:
    """Idempotently add map_key column and index to exploration_node_states tables."""
    async with conn.execute("PRAGMA table_info(exploration_node_states);") as cursor:
        rows = await cursor.fetchall()
    columns = {row[1] for row in rows}
    if not columns:
        return
    if "map_key" not in columns:
        await conn.execute(
            "ALTER TABLE exploration_node_states ADD COLUMN map_key "
            "TEXT NOT NULL DEFAULT 'teyvat';"
        )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_exploration_node_states_map_layer "
        "ON exploration_node_states (map_key, layer_key);"
    )


class Database:
    """Async SQLite connection manager for M1 persistence."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> aiosqlite.Connection:
        if self._conn is not None:
            return self._conn

        if self.db_path != ":memory:" and not self.db_path.startswith("file::memory:"):
            path = Path(self.db_path)
            path.parent.mkdir(parents=True, exist_ok=True)

        conn = await aiosqlite.connect(self.db_path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON;")
        await conn.executescript(SCHEMA_SQL)
        await _migrate_respawn_timers(conn)
        await _migrate_material_node_states(conn)
        await _migrate_weapon_builds(conn)
        await _migrate_exploration_node_states(conn)
        await conn.commit()
        self._conn = conn
        return conn

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database has not been initialized. Call connect() first.")
        return self._conn

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None


async def get_db(request: Request) -> aiosqlite.Connection:
    db: Database = request.app.state.db
    return await db.connect()


_CONNECTION_LOCKS: WeakKeyDictionary[aiosqlite.Connection, asyncio.Lock] = WeakKeyDictionary()


def get_connection_lock(conn: aiosqlite.Connection) -> asyncio.Lock:
    """Return a per-connection asyncio.Lock so read-modify-write transactions serialize cleanly."""
    lock = _CONNECTION_LOCKS.get(conn)
    if lock is None:
        lock = asyncio.Lock()
        _CONNECTION_LOCKS[conn] = lock
    return lock
