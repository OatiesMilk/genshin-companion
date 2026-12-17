"""Atomic SQLite JSON backup export & restore for all 8 user progress tables."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import aiosqlite
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)

from app.db import get_connection_lock
from app.schemas.artifacts import (
    ArtifactSlot,
    ArtifactSourceMode,
    ArtifactSubstat,
    CharacterBuildMatch,
)
from app.schemas.map import PinCategory
from app.schemas.planner import WeaponType
from app.services.ascension import get_character_full_or_none
from app.services.weapon_ascension import get_weapon_full_or_none

BACKUP_SCHEMA_VERSION = 1
MAX_BACKUP_ROWS_PER_TABLE = 10_000
MAX_BACKUP_TOTAL_ROWS = 50_000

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

_ALLOWED_DAYS: frozenset[str] = frozenset(
    {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}
)

FiniteNumber = StrictInt | StrictFloat
BitFlag = Annotated[int, Field(strict=True, ge=0, le=1)]


def _validate_iso_datetime(value: str) -> str:
    if not value or value != value.strip():
        raise ValueError("Timestamp must not have leading or trailing whitespace.")
    datetime.fromisoformat(value)
    return value


def _validate_finite(value: int | float) -> int | float:
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("Numeric value must be finite.")
    return value


def _validate_progress_json_str(value: str) -> str:
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("progress_json must be a JSON object.")
    for key, count in parsed.items():
        if not isinstance(key, str) or not key or len(key) > 120:
            raise ValueError("progress_json keys must be non-empty strings (max 120 chars).")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("progress_json counts must be non-negative integers.")
    return value


class _MapPinBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictInt | None = Field(default=None, ge=1)
    title: StrictStr = Field(min_length=1, max_length=200)
    category: PinCategory
    region: StrictStr = Field(min_length=1, max_length=120)
    x: FiniteNumber = Field(ge=-4096.0, le=4096.0)
    y: FiniteNumber = Field(ge=-4096.0, le=4096.0)
    notes: StrictStr = Field(default="", max_length=2000)
    collected: BitFlag = 0
    is_custom: BitFlag = 1
    route_order: StrictInt | None = Field(default=None, ge=1, le=100_000)
    created_at: StrictStr
    updated_at: StrictStr

    @field_validator("x", "y")
    @classmethod
    def _check_finite(cls, value: int | float) -> int | float:
        return _validate_finite(value)

    @field_validator("created_at", "updated_at")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_iso_datetime(value)


class _ExplorationNodeBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layer_key: StrictStr = Field(min_length=1, max_length=120)
    node_id: StrictStr = Field(min_length=1, max_length=200)
    collected_at: StrictStr
    map_key: StrictStr = Field(default="teyvat", min_length=1, max_length=64)

    @field_validator("collected_at")
    @classmethod
    def _check_date(cls, value: str) -> str:
        return _validate_iso_datetime(value)


class _MaterialNodeBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_key: StrictStr = Field(min_length=1, max_length=120)
    node_id: StrictStr = Field(min_length=1, max_length=200)
    collected_at: StrictStr
    respawn_at: StrictStr
    credited_builds_json: StrictStr = Field(default="[]", max_length=10_000)

    @field_validator("collected_at", "respawn_at")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_iso_datetime(value)

    @field_validator("credited_builds_json")
    @classmethod
    def _check_credited_builds(cls, value: str) -> str:
        parsed = json.loads(value)
        if not isinstance(parsed, list):
            raise ValueError("credited_builds_json must be a JSON array.")
        for item in parsed:
            if isinstance(item, bool) or not isinstance(item, int) or item < 0:
                raise ValueError("credited_builds_json entries must be non-negative integers.")
        return value


class _FarmingGoalBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictInt | None = Field(default=None, ge=1)
    goal_type: Literal["character", "weapon"]
    target_name: StrictStr = Field(min_length=1, max_length=200)
    material_name: StrictStr = Field(min_length=1, max_length=200)
    domain_name: StrictStr = Field(min_length=1, max_length=200)
    open_days: StrictStr = Field(min_length=2, max_length=500)
    current_count: StrictInt = Field(default=0, ge=0, le=2_147_483_647)
    target_count: StrictInt = Field(default=1, ge=1, le=2_147_483_647)
    completed: BitFlag = 0
    priority: StrictInt = Field(default=1, ge=1, le=5)
    notes: StrictStr = Field(default="", max_length=2000)
    created_at: StrictStr
    updated_at: StrictStr

    @field_validator("open_days")
    @classmethod
    def _check_open_days(cls, value: str) -> str:
        parsed = json.loads(value)
        if not isinstance(parsed, list) or not parsed:
            raise ValueError("open_days must be a non-empty JSON array.")
        for item in parsed:
            if not isinstance(item, str) or item not in _ALLOWED_DAYS:
                raise ValueError(f"Invalid open_days entry: {item!r}.")
        return value

    @field_validator("created_at", "updated_at")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_iso_datetime(value)


class _CharacterBuildBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictInt | None = Field(default=None, ge=1)
    character_key: StrictStr = Field(min_length=1, max_length=120)
    character_name: StrictStr = Field(min_length=1, max_length=120)
    element: StrictStr = Field(min_length=1, max_length=40)
    is_prefarm: BitFlag = 0
    current_level: StrictInt = Field(default=1, ge=1, le=90)
    current_ascended: BitFlag = 0
    target_level: StrictInt = Field(default=90, ge=1, le=90)
    normal_current: StrictInt = Field(default=1, ge=1, le=10)
    normal_target: StrictInt = Field(default=9, ge=1, le=10)
    skill_current: StrictInt = Field(default=1, ge=1, le=10)
    skill_target: StrictInt = Field(default=9, ge=1, le=10)
    burst_current: StrictInt = Field(default=1, ge=1, le=10)
    burst_target: StrictInt = Field(default=9, ge=1, le=10)
    progress_json: StrictStr = Field(default="{}", max_length=50_000)
    completed: BitFlag = 0
    created_at: StrictStr
    updated_at: StrictStr

    @field_validator("character_key")
    @classmethod
    def _check_character_key(cls, value: str) -> str:
        if get_character_full_or_none(value) is None:
            raise ValueError(f"Unknown character_key: {value!r}.")
        return value

    @field_validator("progress_json")
    @classmethod
    def _check_progress(cls, value: str) -> str:
        return _validate_progress_json_str(value)

    @field_validator("created_at", "updated_at")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_iso_datetime(value)


class _WeaponBuildBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictInt | None = Field(default=None, ge=1)
    weapon_key: StrictStr = Field(min_length=1, max_length=120)
    weapon_name: StrictStr = Field(min_length=1, max_length=160)
    weapon_type: WeaponType
    rarity: StrictInt = Field(ge=4, le=5)
    is_prefarm: BitFlag = 0
    equipped_by: StrictStr | None = Field(default=None, max_length=120)
    refinement: StrictInt = Field(default=1, ge=1, le=5)
    current_level: StrictInt = Field(default=1, ge=1, le=90)
    current_ascended: BitFlag = 0
    target_level: StrictInt = Field(default=90, ge=1, le=90)
    target_ascended: BitFlag = 0
    progress_json: StrictStr = Field(default="{}", max_length=50_000)
    completed: BitFlag = 0
    created_at: StrictStr
    updated_at: StrictStr

    @field_validator("weapon_key")
    @classmethod
    def _check_weapon_key(cls, value: str) -> str:
        if get_weapon_full_or_none(value) is None:
            raise ValueError(f"Unknown weapon_key: {value!r}.")
        return value

    @field_validator("progress_json")
    @classmethod
    def _check_progress(cls, value: str) -> str:
        return _validate_progress_json_str(value)

    @field_validator("created_at", "updated_at")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_iso_datetime(value)


class _RespawnTimerBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictInt | None = Field(default=None, ge=1)
    label: StrictStr = Field(min_length=1, max_length=200)
    category: Literal["local_specialty", "world_boss", "custom"]
    duration_seconds: StrictInt = Field(ge=1, le=31_536_000)
    started_at: StrictStr
    expires_at: StrictStr
    material_key: StrictStr | None = Field(default=None, max_length=120)
    harvested_count: StrictInt = Field(default=1, ge=1, le=100_000)

    @field_validator("started_at", "expires_at")
    @classmethod
    def _check_dates(cls, value: str) -> str:
        return _validate_iso_datetime(value)


class _ScannedArtifactBackupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictInt | None = Field(default=None, ge=1)
    set_name: StrictStr = Field(min_length=1, max_length=160)
    set_key: StrictStr = Field(min_length=1, max_length=120)
    slot: ArtifactSlot
    slot_label: StrictStr = Field(min_length=1, max_length=80)
    rarity: StrictInt = Field(default=5, ge=1, le=5)
    level: StrictInt = Field(default=0, ge=0, le=20)
    main_stat_key: StrictStr = Field(min_length=1, max_length=80)
    main_stat_label: StrictStr = Field(min_length=1, max_length=80)
    main_stat_value: FiniteNumber
    main_stat_is_percent: BitFlag = 1
    substats_json: StrictStr = Field(max_length=20_000)
    cv: FiniteNumber
    rv_percent: FiniteNumber
    projected_min_cv: FiniteNumber
    projected_max_cv: FiniteNumber
    projected_avg_cv: FiniteNumber
    projected_min_rv: FiniteNumber
    projected_max_rv: FiniteNumber
    top_characters_json: StrictStr = Field(max_length=20_000)
    source_mode: ArtifactSourceMode = "ocr"
    raw_ocr_text: StrictStr = Field(default="", max_length=20_000)
    scanned_at: StrictStr

    @field_validator(
        "main_stat_value",
        "cv",
        "rv_percent",
        "projected_min_cv",
        "projected_max_cv",
        "projected_avg_cv",
        "projected_min_rv",
        "projected_max_rv",
    )
    @classmethod
    def _check_finite(cls, value: int | float) -> int | float:
        return _validate_finite(value)

    @field_validator("substats_json")
    @classmethod
    def _check_substats(cls, value: str) -> str:
        parsed = json.loads(value)
        if not isinstance(parsed, list) or len(parsed) > 4:
            raise ValueError("substats_json must be a JSON list of at most 4 substats.")
        for item in parsed:
            ArtifactSubstat.model_validate(item)
        return value

    @field_validator("top_characters_json")
    @classmethod
    def _check_top_characters(cls, value: str) -> str:
        parsed = json.loads(value)
        if not isinstance(parsed, list) or len(parsed) > 3:
            raise ValueError("top_characters_json must be a JSON list of at most 3 matches.")
        for item in parsed:
            CharacterBuildMatch.model_validate(item)
        return value

    @field_validator("scanned_at")
    @classmethod
    def _check_date(cls, value: str) -> str:
        return _validate_iso_datetime(value)


_BACKUP_ROW_MODELS: dict[str, type[BaseModel]] = {
    "map_pins": _MapPinBackupRow,
    "exploration_node_states": _ExplorationNodeBackupRow,
    "material_node_states": _MaterialNodeBackupRow,
    "farming_goals": _FarmingGoalBackupRow,
    "character_builds": _CharacterBuildBackupRow,
    "weapon_builds": _WeaponBuildBackupRow,
    "respawn_timers": _RespawnTimerBackupRow,
    "scanned_artifacts": _ScannedArtifactBackupRow,
}


class BackupValidationError(ValueError):
    """Raised when an imported backup payload fails schema or constraint validation."""


async def _get_table_columns(
    conn: aiosqlite.Connection,
    table_name: str,
) -> list[str]:
    async with conn.execute(f'PRAGMA table_info("{table_name}");') as cursor:
        rows = await cursor.fetchall()
    return [str(row[1]) for row in rows]


async def export_user_backup(conn: aiosqlite.Connection) -> dict[str, Any]:
    """Export all 8 user SQLite tables into a versioned JSON-serializable envelope."""
    tables: dict[str, list[dict[str, Any]]] = {}
    lock = get_connection_lock(conn)
    async with lock:
        for table in USER_BACKUP_TABLES:
            async with conn.execute(f'SELECT * FROM "{table}";') as cursor:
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

    total_rows = 0
    for table in USER_BACKUP_TABLES:
        raw_rows = tables[table]
        if not isinstance(raw_rows, list):
            raise BackupValidationError(f"Table '{table}' must be a list of rows.")
        if len(raw_rows) > MAX_BACKUP_ROWS_PER_TABLE:
            raise BackupValidationError(
                f"Table '{table}' exceeds maximum allowed row count ({MAX_BACKUP_ROWS_PER_TABLE})."
            )
        total_rows += len(raw_rows)
    if total_rows > MAX_BACKUP_TOTAL_ROWS:
        raise BackupValidationError(
            f"Backup total row count ({total_rows}) exceeds maximum ({MAX_BACKUP_TOTAL_ROWS})."
        )

    lock = get_connection_lock(conn)
    restored_counts: dict[str, int] = {}

    async with lock:
        allowed_cols: dict[str, set[str]] = {}
        for table in USER_BACKUP_TABLES:
            cols = await _get_table_columns(conn, table)
            allowed_cols[table] = set(cols)

        # Pre-validate all rows, column names, and domain schemas before modifying anything
        validated_inserts: list[tuple[str, list[str], list[tuple[Any, ...]]]] = []
        for table in USER_BACKUP_TABLES:
            raw_rows = tables[table]
            table_valid_cols = allowed_cols[table]
            row_model = _BACKUP_ROW_MODELS[table]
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
                try:
                    validated_row = row_model.model_validate(row).model_dump()
                except (ValidationError, ValueError) as exc:
                    raise BackupValidationError(
                        f"Table '{table}' row {idx} failed schema validation: {exc}"
                    ) from exc

                cols = [c for c in row if c in table_valid_cols]
                if not cols:
                    raise BackupValidationError(
                        f"Table '{table}' contains an empty row object."
                    )
                validated_inserts.append(
                    (table, cols, [tuple(validated_row[c] for c in cols)])
                )
            restored_counts[table] = len(raw_rows)

        # Atomic transaction: always roll back on ANY error or cancellation before releasing lock
        try:
            await conn.execute("BEGIN IMMEDIATE;")
            for table in USER_BACKUP_TABLES:
                await conn.execute(f'DELETE FROM "{table}";')

            for table, cols, values_list in validated_inserts:
                col_sql = ", ".join(f'"{c}"' for c in cols)
                placeholders = ", ".join("?" for _ in cols)
                await conn.executemany(
                    f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders});',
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
