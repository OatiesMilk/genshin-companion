"""Atomic SQLite JSON backup export & restore for all 8 user progress tables."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import aiosqlite

from app.db import get_connection_lock

BACKUP_SCHEMA_VERSION = 1

USER_BACKUP_TABLES: tuple[str, ...] = (
    "map_pins",
    "exploration_node_states",
    "material_node_states",
    "farming_goals",
    "character_builds",
    "weapon_builds",
    "respawn_timers",
    "scanned_artifacts",
)


class BackupValidationError(ValueError):
    """Raised when an imported backup payload fails schema or constraint validation."""


async def _get_table_columns(
    conn: aiosqlite.Connection,
    table_name: str,
) -> list[str]:
    async with conn.execute(f"PRAGMA table_info({table_name});") as cursor:
        rows = await cursor.fetchall()
    return [str(row[1]) for row in rows]


async def export_user_backup(conn: aiosqlite.Connection) -> dict[str, Any]:
    """Export all 8 user SQLite tables into a versioned JSON-serializable envelope."""
    tables: dict[str, list[dict[str, Any]]] = {}
    lock = get_connection_lock(conn)
    async with lock:
        for table in USER_BACKUP_TABLES:
            async with conn.execute(f"SELECT * FROM {table};") as cursor:
                rows = await cursor.fetchall()
                tables[table] = [dict(row) for row in rows]

    return {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "exported_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "tables": tables,
    }


async def import_user_backup(
    conn: aiosqlite.Connection,
    *,
    schema_version: int,
    tables: dict[str, list[dict[str, Any]]],
) -> dict[str, int]:
    """Atomically replace all 8 user tables from a validated backup payload."""
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version != BACKUP_SCHEMA_VERSION
    ):
        raise BackupValidationError(
            f"Unsupported backup schema_version={schema_version!r}; "
            f"expected integer {BACKUP_SCHEMA_VERSION}."
        )

    unknown_tables = set(tables.keys()) - set(USER_BACKUP_TABLES)
    if unknown_tables:
        raise BackupValidationError(
            f"Unknown backup tables: {', '.join(sorted(unknown_tables))}."
        )

    missing_tables = set(USER_BACKUP_TABLES) - set(tables.keys())
    if missing_tables:
        raise BackupValidationError(
            f"Missing required backup tables: {', '.join(sorted(missing_tables))}."
        )

    lock = get_connection_lock(conn)
    restored_counts: dict[str, int] = {}

    async with lock:
        allowed_cols: dict[str, set[str]] = {}
        for table in USER_BACKUP_TABLES:
            cols = await _get_table_columns(conn, table)
            allowed_cols[table] = set(cols)

        # Pre-validate all rows and column names before modifying anything
        validated_inserts: list[tuple[str, list[str], list[tuple[Any, ...]]]] = []
        for table in USER_BACKUP_TABLES:
            raw_rows = tables[table]
            if not isinstance(raw_rows, list):
                raise BackupValidationError(f"Table '{table}' must be a list of rows.")
            table_valid_cols = allowed_cols[table]
            for idx, row in enumerate(raw_rows):
                if not isinstance(row, dict):
                    raise BackupValidationError(
                        f"Table '{table}' row {idx} must be an object."
                    )
                bad_cols = set(row.keys()) - table_valid_cols
                if bad_cols:
                    raise BackupValidationError(
                        f"Table '{table}' row {idx} has unknown columns: "
                        f"{', '.join(sorted(bad_cols))}."
                    )
            if raw_rows:
                # Use deterministic column order per row to handle partial dicts cleanly
                for row in raw_rows:
                    cols = [c for c in row if c in table_valid_cols]
                    if not cols:
                        raise BackupValidationError(
                            f"Table '{table}' contains an empty row object."
                        )
                    validated_inserts.append((table, cols, [tuple(row[c] for c in cols)]))
            restored_counts[table] = len(raw_rows)

        # Atomic transaction: always roll back on ANY error or cancellation before releasing lock
        try:
            await conn.execute("BEGIN IMMEDIATE;")
            for table in USER_BACKUP_TABLES:
                await conn.execute(f"DELETE FROM {table};")

            for table, cols, values_list in validated_inserts:
                col_sql = ", ".join(cols)
                placeholders = ", ".join("?" for _ in cols)
                await conn.executemany(
                    f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders});",
                    values_list,
                )

            await conn.commit()
        except Exception as exc:
            await conn.rollback()
            raise BackupValidationError(f"Backup restore failed validation: {exc}") from exc
        except BaseException:
            # Ensure CancelledError / KeyboardInterrupt rolls back before releasing lock
            await conn.rollback()
            raise

    return restored_counts
