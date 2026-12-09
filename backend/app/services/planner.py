from __future__ import annotations

import json
from datetime import UTC, datetime

import aiosqlite

from app.db import get_connection_lock
from app.schemas.planner import (
    CharacterBuildCreate,
    CharacterBuildResponse,
    CharacterBuildUpdate,
    DayOfWeek,
    FarmingGoalCreate,
    FarmingGoalResponse,
    FarmingGoalUpdate,
    WeaponBuildCreate,
    WeaponBuildResponse,
    WeaponBuildUpdate,
    _validate_target_bounds,
    normalize_weapon_ascended,
    validate_weapon_target_bounds,
)
from app.services.ascension import (
    CharacterFullRecord,
    compute_ascension_materials,
    get_character_full_or_none,
    get_character_material_keys,
    is_domain_open_today,
)
from app.services.weapon_ascension import (
    WeaponFullRecord,
    compute_weapon_ascension_materials,
    get_weapon_full_or_none,
    get_weapon_material_keys,
)


def _row_to_goal(row: aiosqlite.Row) -> FarmingGoalResponse:
    return FarmingGoalResponse(
        id=row["id"],
        goal_type=row["goal_type"],
        target_name=row["target_name"],
        material_name=row["material_name"],
        domain_name=row["domain_name"],
        open_days=json.loads(row["open_days"]),
        current_count=row["current_count"],
        target_count=row["target_count"],
        completed=bool(row["completed"]),
        priority=row["priority"],
        notes=row["notes"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


async def list_goals(
    conn: aiosqlite.Connection,
    completed: bool | None = None,
) -> list[FarmingGoalResponse]:
    if completed is None:
        query = (
            "SELECT * FROM farming_goals "
            "ORDER BY completed ASC, priority DESC, id ASC"
        )
        params: tuple = ()
    else:
        query = (
            "SELECT * FROM farming_goals "
            "WHERE completed = ? "
            "ORDER BY completed ASC, priority DESC, id ASC"
        )
        params = (1 if completed else 0,)

    async with conn.execute(query, params) as cursor:
        rows = await cursor.fetchall()
    return [_row_to_goal(row) for row in rows]


async def get_goal_by_id(
    conn: aiosqlite.Connection,
    goal_id: int,
) -> FarmingGoalResponse | None:
    async with conn.execute(
        "SELECT * FROM farming_goals WHERE id = ?",
        (goal_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return _row_to_goal(row) if row is not None else None


async def create_goal(
    conn: aiosqlite.Connection,
    payload: FarmingGoalCreate,
) -> FarmingGoalResponse:
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    open_days_json = json.dumps(payload.open_days)
    completed_int = 0

    async with conn.execute(
        """
        INSERT INTO farming_goals (
            goal_type, target_name, material_name, domain_name, open_days,
            current_count, target_count, completed, priority, notes,
            created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload.goal_type,
            payload.target_name,
            payload.material_name,
            payload.domain_name,
            open_days_json,
            payload.current_count,
            payload.target_count,
            completed_int,
            payload.priority,
            payload.notes,
            now_iso,
            now_iso,
        ),
    ) as cursor:
        goal_id = cursor.lastrowid
    await conn.commit()

    created = await get_goal_by_id(conn, int(goal_id))
    assert created is not None
    return created


async def update_goal(
    conn: aiosqlite.Connection,
    goal_id: int,
    payload: FarmingGoalUpdate,
) -> FarmingGoalResponse | None:
    existing = await get_goal_by_id(conn, goal_id)
    if existing is None:
        return None

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return existing

    column_values: dict[str, object] = {}
    for field_name, value in updates.items():
        if field_name == "open_days" and value is not None:
            column_values["open_days"] = json.dumps(value)
        elif field_name == "completed" and value is not None:
            column_values["completed"] = 1 if value else 0
        elif value is not None:
            column_values[field_name] = value

    if not column_values:
        return existing

    column_values["updated_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    set_clause = ", ".join(f"{col} = ?" for col in column_values)
    params = [*column_values.values(), goal_id]

    await conn.execute(
        f"UPDATE farming_goals SET {set_clause} WHERE id = ?",
        params,
    )
    await conn.commit()
    return await get_goal_by_id(conn, goal_id)


async def delete_goal(
    conn: aiosqlite.Connection,
    goal_id: int,
) -> bool:
    async with conn.execute(
        "DELETE FROM farming_goals WHERE id = ?",
        (goal_id,),
    ) as cursor:
        deleted = cursor.rowcount > 0
    await conn.commit()
    return deleted


class UnknownCharacterError(Exception):
    """Raised when a character_key does not exist in characters_full.json."""


class UnknownWeaponError(Exception):
    """Raised when a weapon_key does not exist in weapons_full.json."""


class UnknownBuildMaterialError(Exception):
    """Raised when a material_key does not belong to the build's material set."""


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _row_to_build(
    row: aiosqlite.Row,
    *,
    server_day: DayOfWeek,
) -> CharacterBuildResponse:
    char: CharacterFullRecord | None = get_character_full_or_none(row["character_key"])
    if char is None:
        raise UnknownCharacterError(f"Unknown character_key '{row['character_key']}'")

    progress_raw = json.loads(row["progress_json"] or "{}")
    progress: dict[str, int] = {
        str(k): max(0, int(v)) for k, v in progress_raw.items()
    }

    current_level = int(row["current_level"])
    current_ascended = bool(row["current_ascended"])
    target_level = int(row["target_level"])
    normal_current = int(row["normal_current"])
    normal_target = int(row["normal_target"])
    skill_current = int(row["skill_current"])
    skill_target = int(row["skill_target"])
    burst_current = int(row["burst_current"])
    burst_target = int(row["burst_target"])

    computed = compute_ascension_materials(
        char,
        current_level=current_level,
        current_ascended=current_ascended,
        target_level=target_level,
        normal_current=normal_current,
        normal_target=normal_target,
        skill_current=skill_current,
        skill_target=skill_target,
        burst_current=burst_current,
        burst_target=burst_target,
        progress=progress,
    )
    open_today = server_day == "Sunday" or server_day in char.open_days

    return CharacterBuildResponse(
        id=int(row["id"]),
        character_key=char.key,
        character_name=char.name,
        element=char.element,
        rarity=char.rarity,
        region=char.region,
        is_prefarm=bool(row["is_prefarm"]),
        current_level=current_level,
        current_ascended=current_ascended,
        target_level=target_level,
        normal_current=normal_current,
        normal_target=normal_target,
        skill_current=skill_current,
        skill_target=skill_target,
        burst_current=burst_current,
        burst_target=burst_target,
        talent_series=char.talent_series,
        talent_domain=char.talent_domain,
        open_days=char.open_days,
        open_today=open_today,
        core_materials=computed.core_materials,
        extra_materials=computed.extra_materials,
        estimated_resin=computed.estimated_resin,
        completed=bool(row["completed"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


async def list_builds(
    conn: aiosqlite.Connection,
    *,
    completed: bool | None = None,
    server_day: DayOfWeek,
) -> list[CharacterBuildResponse]:
    if completed is None:
        query = "SELECT * FROM character_builds ORDER BY completed ASC, id ASC"
        params: tuple = ()
    else:
        query = (
            "SELECT * FROM character_builds "
            "WHERE completed = ? "
            "ORDER BY completed ASC, id ASC"
        )
        params = (1 if completed else 0,)

    async with conn.execute(query, params) as cursor:
        rows = await cursor.fetchall()
    return [_row_to_build(row, server_day=server_day) for row in rows]


async def get_build_by_id(
    conn: aiosqlite.Connection,
    build_id: int,
    *,
    server_day: DayOfWeek,
) -> CharacterBuildResponse | None:
    async with conn.execute(
        "SELECT * FROM character_builds WHERE id = ?",
        (build_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return _row_to_build(row, server_day=server_day) if row is not None else None


async def create_build(
    conn: aiosqlite.Connection,
    payload: CharacterBuildCreate,
    *,
    server_day: DayOfWeek,
) -> CharacterBuildResponse:
    char = get_character_full_or_none(payload.character_key)
    if char is None:
        raise UnknownCharacterError(f"Unknown character '{payload.character_key}'.")

    valid_keys = get_character_material_keys(char)
    filtered_progress = {
        k: max(0, int(v)) for k, v in payload.progress.items() if k in valid_keys
    }
    now_iso = _utc_now_iso()

    async with conn.execute(
        """
        INSERT INTO character_builds (
            character_key, character_name, element, is_prefarm,
            current_level, current_ascended, target_level,
            normal_current, normal_target,
            skill_current, skill_target,
            burst_current, burst_target,
            progress_json, completed, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
        """,
        (
            char.key,
            char.name,
            char.element,
            1 if payload.is_prefarm else 0,
            payload.current_level,
            1 if payload.current_ascended else 0,
            payload.target_level,
            payload.normal_current,
            payload.normal_target,
            payload.skill_current,
            payload.skill_target,
            payload.burst_current,
            payload.burst_target,
            json.dumps(filtered_progress),
            now_iso,
            now_iso,
        ),
    ) as cursor:
        build_id = cursor.lastrowid
    await conn.commit()

    created = await get_build_by_id(conn, int(build_id), server_day=server_day)
    assert created is not None
    return created


async def update_build(
    conn: aiosqlite.Connection,
    build_id: int,
    payload: CharacterBuildUpdate,
    *,
    server_day: DayOfWeek,
) -> CharacterBuildResponse | None:
    async with get_connection_lock(conn):
        async with conn.execute(
            "SELECT * FROM character_builds WHERE id = ?",
            (build_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            return _row_to_build(row, server_day=server_day)

        merged_current_level = int(updates.get("current_level", row["current_level"]))
        merged_target_level = int(updates.get("target_level", row["target_level"]))
        merged_normal_cur = int(updates.get("normal_current", row["normal_current"]))
        merged_normal_tgt = int(updates.get("normal_target", row["normal_target"]))
        merged_skill_cur = int(updates.get("skill_current", row["skill_current"]))
        merged_skill_tgt = int(updates.get("skill_target", row["skill_target"]))
        merged_burst_cur = int(updates.get("burst_current", row["burst_current"]))
        merged_burst_tgt = int(updates.get("burst_target", row["burst_target"]))

        _validate_target_bounds(
            merged_current_level,
            merged_target_level,
            merged_normal_cur,
            merged_normal_tgt,
            merged_skill_cur,
            merged_skill_tgt,
            merged_burst_cur,
            merged_burst_tgt,
        )

        column_values: dict[str, object] = {}
        for field_name, value in updates.items():
            if field_name in ("is_prefarm", "current_ascended", "completed"):
                column_values[field_name] = 1 if value else 0
            else:
                column_values[field_name] = value

        column_values["updated_at"] = _utc_now_iso()
        set_clause = ", ".join(f"{col} = ?" for col in column_values)
        params = [*column_values.values(), build_id]

        await conn.execute(
            f"UPDATE character_builds SET {set_clause} WHERE id = ?",
            params,
        )
        await conn.commit()
        return await get_build_by_id(conn, build_id, server_day=server_day)


async def update_build_material_progress(
    conn: aiosqlite.Connection,
    build_id: int,
    material_key: str,
    owned_count: int,
    *,
    server_day: DayOfWeek,
) -> CharacterBuildResponse | None:
    async with get_connection_lock(conn):
        async with conn.execute(
            "SELECT * FROM character_builds WHERE id = ?",
            (build_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None

        char = get_character_full_or_none(row["character_key"])
        if char is None:
            raise UnknownCharacterError(f"Unknown character '{row['character_key']}'.")

        normalized_key = material_key.strip().lower()
        valid_keys = get_character_material_keys(char)
        if normalized_key not in valid_keys:
            raise UnknownBuildMaterialError(
                f"Material '{material_key}' is not part of {char.name}'s "
                "ascension/talent materials."
            )

        progress_raw = json.loads(row["progress_json"] or "{}")
        progress = {str(k): max(0, int(v)) for k, v in progress_raw.items()}
        progress[normalized_key] = max(0, int(owned_count))

        await conn.execute(
            "UPDATE character_builds SET progress_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(progress), _utc_now_iso(), build_id),
        )
        await conn.commit()
        return await get_build_by_id(conn, build_id, server_day=server_day)


async def delete_build(
    conn: aiosqlite.Connection,
    build_id: int,
) -> bool:
    async with conn.execute(
        "DELETE FROM character_builds WHERE id = ?",
        (build_id,),
    ) as cursor:
        deleted = cursor.rowcount > 0
    await conn.commit()
    return deleted


def _row_to_weapon_build(
    row: aiosqlite.Row,
    *,
    server_day: DayOfWeek,
) -> WeaponBuildResponse:
    weapon: WeaponFullRecord | None = get_weapon_full_or_none(row["weapon_key"])
    if weapon is None:
        raise UnknownWeaponError(f"Unknown weapon_key '{row['weapon_key']}'")

    progress_raw = json.loads(row["progress_json"] or "{}")
    progress: dict[str, int] = {
        str(k): max(0, int(v)) for k, v in progress_raw.items()
    }

    current_level = int(row["current_level"])
    current_ascended = normalize_weapon_ascended(current_level, bool(row["current_ascended"]))
    target_level = int(row["target_level"])
    target_ascended = normalize_weapon_ascended(target_level, bool(row["target_ascended"]))

    computed = compute_weapon_ascension_materials(
        weapon,
        current_level=current_level,
        current_ascended=current_ascended,
        target_level=target_level,
        target_ascended=target_ascended,
        progress=progress,
    )

    return WeaponBuildResponse(
        id=int(row["id"]),
        weapon_key=weapon.key,
        weapon_name=weapon.name,
        weapon_type=weapon.weapon_type,
        rarity=weapon.rarity,
        is_prefarm=bool(row["is_prefarm"]),
        equipped_by=row["equipped_by"],
        refinement=int(row["refinement"]),
        current_level=current_level,
        current_ascended=current_ascended,
        target_level=target_level,
        target_ascended=target_ascended,
        material_series=weapon.material_series,
        domain_name=weapon.domain_name,
        domain_region=weapon.domain_region,
        open_days=weapon.open_days,
        open_today=is_domain_open_today(weapon.open_days, server_day),
        core_materials=computed.core_materials,
        extra_materials=computed.extra_materials,
        estimated_resin=computed.estimated_resin,
        total_mora=computed.total_mora,
        total_exp=computed.total_exp,
        completed=bool(row["completed"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


async def list_weapon_builds(
    conn: aiosqlite.Connection,
    *,
    completed: bool | None = None,
    server_day: DayOfWeek,
) -> list[WeaponBuildResponse]:
    if completed is None:
        query = "SELECT * FROM weapon_builds ORDER BY completed ASC, id ASC"
        params: tuple = ()
    else:
        query = (
            "SELECT * FROM weapon_builds "
            "WHERE completed = ? "
            "ORDER BY completed ASC, id ASC"
        )
        params = (1 if completed else 0,)

    async with conn.execute(query, params) as cursor:
        rows = await cursor.fetchall()
    return [_row_to_weapon_build(row, server_day=server_day) for row in rows]


async def get_weapon_build_by_id(
    conn: aiosqlite.Connection,
    build_id: int,
    *,
    server_day: DayOfWeek,
) -> WeaponBuildResponse | None:
    async with conn.execute(
        "SELECT * FROM weapon_builds WHERE id = ?",
        (build_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return _row_to_weapon_build(row, server_day=server_day) if row is not None else None


async def create_weapon_build(
    conn: aiosqlite.Connection,
    payload: WeaponBuildCreate,
    *,
    server_day: DayOfWeek,
) -> WeaponBuildResponse:
    weapon = get_weapon_full_or_none(payload.weapon_key)
    if weapon is None:
        raise UnknownWeaponError(f"Unknown weapon '{payload.weapon_key}'.")

    valid_keys = get_weapon_material_keys(weapon)
    filtered_progress = {
        k.lower(): max(0, int(v))
        for k, v in payload.progress.items()
        if k.lower() in valid_keys
    }
    norm_cur, norm_tgt = validate_weapon_target_bounds(
        payload.current_level,
        payload.current_ascended,
        payload.target_level,
        payload.target_ascended,
    )
    now_iso = _utc_now_iso()

    async with conn.execute(
        """
        INSERT INTO weapon_builds (
            weapon_key, weapon_name, weapon_type, rarity,
            is_prefarm, equipped_by, refinement,
            current_level, current_ascended, target_level, target_ascended,
            progress_json, completed, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
        """,
        (
            weapon.key,
            weapon.name,
            weapon.weapon_type,
            weapon.rarity,
            1 if payload.is_prefarm else 0,
            payload.equipped_by,
            payload.refinement,
            payload.current_level,
            1 if norm_cur else 0,
            payload.target_level,
            1 if norm_tgt else 0,
            json.dumps(filtered_progress),
            now_iso,
            now_iso,
        ),
    ) as cursor:
        build_id = cursor.lastrowid
    await conn.commit()

    created = await get_weapon_build_by_id(conn, int(build_id), server_day=server_day)
    assert created is not None
    return created


async def update_weapon_build(
    conn: aiosqlite.Connection,
    build_id: int,
    payload: WeaponBuildUpdate,
    *,
    server_day: DayOfWeek,
) -> WeaponBuildResponse | None:
    async with get_connection_lock(conn):
        async with conn.execute(
            "SELECT * FROM weapon_builds WHERE id = ?",
            (build_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            return _row_to_weapon_build(row, server_day=server_day)

        merged_current_level = int(updates.get("current_level", row["current_level"]))
        merged_current_ascended = bool(
            updates.get("current_ascended", row["current_ascended"])
        )
        merged_target_level = int(updates.get("target_level", row["target_level"]))
        merged_target_ascended = bool(
            updates.get("target_ascended", row["target_ascended"])
        )

        norm_cur, norm_tgt = validate_weapon_target_bounds(
            merged_current_level,
            merged_current_ascended,
            merged_target_level,
            merged_target_ascended,
        )

        column_values: dict[str, object] = {}
        for field_name, value in updates.items():
            if field_name in ("is_prefarm", "completed"):
                column_values[field_name] = 1 if value else 0
            elif field_name == "equipped_by":
                # Preserve explicit NULL so callers can clear equipped_by
                column_values["equipped_by"] = value
            elif field_name in ("current_ascended", "target_ascended"):
                continue
            else:
                column_values[field_name] = value

        if any(
            k in updates
            for k in ("current_level", "current_ascended", "target_level", "target_ascended")
        ):
            column_values["current_ascended"] = 1 if norm_cur else 0
            column_values["target_ascended"] = 1 if norm_tgt else 0

        column_values["updated_at"] = _utc_now_iso()
        set_clause = ", ".join(f"{col} = ?" for col in column_values)
        params = [*column_values.values(), build_id]

        await conn.execute(
            f"UPDATE weapon_builds SET {set_clause} WHERE id = ?",
            params,
        )
        await conn.commit()
        return await get_weapon_build_by_id(conn, build_id, server_day=server_day)


async def update_weapon_build_material_progress(
    conn: aiosqlite.Connection,
    build_id: int,
    material_key: str,
    owned_count: int,
    *,
    server_day: DayOfWeek,
) -> WeaponBuildResponse | None:
    async with get_connection_lock(conn):
        async with conn.execute(
            "SELECT * FROM weapon_builds WHERE id = ?",
            (build_id,),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            return None

        weapon = get_weapon_full_or_none(row["weapon_key"])
        if weapon is None:
            raise UnknownWeaponError(f"Unknown weapon '{row['weapon_key']}'.")

        normalized_key = material_key.strip().lower()
        valid_keys = get_weapon_material_keys(weapon)
        if normalized_key not in valid_keys:
            raise UnknownBuildMaterialError(
                f"Material '{material_key}' is not part of {weapon.name}'s "
                "ascension materials."
            )

        progress_raw = json.loads(row["progress_json"] or "{}")
        progress = {str(k): max(0, int(v)) for k, v in progress_raw.items()}
        progress[normalized_key] = max(0, int(owned_count))

        await conn.execute(
            "UPDATE weapon_builds SET progress_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(progress), _utc_now_iso(), build_id),
        )
        await conn.commit()
        return await get_weapon_build_by_id(conn, build_id, server_day=server_day)


async def delete_weapon_build(
    conn: aiosqlite.Connection,
    build_id: int,
) -> bool:
    async with conn.execute(
        "DELETE FROM weapon_builds WHERE id = ?",
        (build_id,),
    ) as cursor:
        deleted = cursor.rowcount > 0
    await conn.commit()
    return deleted
