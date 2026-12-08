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
