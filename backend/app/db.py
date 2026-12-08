from __future__ import annotations

from pathlib import Path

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
    expires_at TEXT NOT NULL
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
"""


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
