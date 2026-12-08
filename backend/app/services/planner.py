from __future__ import annotations

import json
from datetime import UTC, datetime

import aiosqlite

from app.schemas.planner import (
    FarmingGoalCreate,
    FarmingGoalResponse,
    FarmingGoalUpdate,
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
