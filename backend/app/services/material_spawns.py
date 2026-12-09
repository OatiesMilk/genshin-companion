from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import aiosqlite

from app.config import DATA_DIR
from app.db import get_connection_lock
from app.schemas.map import (
    MaterialCategoryType,
    MaterialNodeActionResponse,
    MaterialOverlayResponse,
    MaterialSpawnNode,
)
from app.schemas.timers import TimerResponse
from app.services.ascension import (
    compute_ascension_materials,
    get_character_full_or_none,
)
from app.services.timers import get_timer_by_id


@dataclass(frozen=True)
class SpawnNodeData:
    node_id: str
    x: float
    y: float
    region: str
    description: str


@dataclass(frozen=True)
class MaterialSpawnEntry:
    material_key: str
    material_name: str
    category: MaterialCategoryType
    respawn_seconds: int
    nodes: tuple[SpawnNodeData, ...]
    nodes_by_id: dict[str, SpawnNodeData]
    boss_key: str | None = None
    boss_name: str | None = None
    drop_name: str | None = None


class UnknownMaterialError(Exception):
    """Raised when material_key does not resolve in material_spawns.json."""


class UnknownMaterialNodeError(Exception):
    """Raised when node_id does not belong to the requested material."""


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)


def _parse_utc(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _to_utc_iso(dt: datetime) -> str:
    return _utc_now(dt).isoformat().replace("+00:00", "Z")


@lru_cache(maxsize=4)
def _load_spawns_bundle(
    data_dir: Path = DATA_DIR,
) -> tuple[dict[str, MaterialSpawnEntry], dict[str, str]]:
    path = data_dir / "material_spawns.json"
    if not path.exists():
        raise FileNotFoundError(f"Required static dataset file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {path}")

    entries: dict[str, MaterialSpawnEntry] = {}
    aliases: dict[str, str] = {}

    for key in sorted(raw):
        item = raw[key]
        nodes = tuple(
            SpawnNodeData(
                node_id=str(n["node_id"]),
                x=float(n["x"]),
                y=float(n["y"]),
                region=str(n["region"]),
                description=str(n["description"]),
            )
            for n in item["nodes"]
        )
        entry = MaterialSpawnEntry(
            material_key=str(item["material_key"]),
            material_name=str(item["material_name"]),
            category=item["category"],
            respawn_seconds=int(item["respawn_seconds"]),
            nodes=nodes,
            nodes_by_id={n.node_id: n for n in nodes},
            boss_key=item.get("boss_key"),
            boss_name=item.get("boss_name"),
            drop_name=item.get("drop_name"),
        )
        entries[entry.material_key] = entry
        aliases[entry.material_key.lower()] = entry.material_key
        if entry.boss_key:
            boss_alias = entry.boss_key.lower()
            aliases.setdefault(boss_alias, entry.material_key)

    return entries, aliases


def resolve_canonical_material_key(
    material_key: str,
    data_dir: Path = DATA_DIR,
) -> str | None:
    """Resolve canonical material_key (supporting boss_key aliases)."""
    normalized = material_key.strip().lower()
    if not normalized:
        return None
    _, aliases = _load_spawns_bundle(data_dir)
    return aliases.get(normalized)


def get_material_entry(
    material_key: str,
    data_dir: Path = DATA_DIR,
) -> MaterialSpawnEntry:
    canonical = resolve_canonical_material_key(material_key, data_dir)
    if canonical is None:
        raise UnknownMaterialError(f"Unknown material '{material_key}'.")
    entries, _ = _load_spawns_bundle(data_dir)
    return entries[canonical]


async def _purge_and_fetch_active_nodes(
    conn: aiosqlite.Connection,
    canonical_key: str,
    now_dt: datetime,
) -> dict[str, tuple[datetime, datetime]]:
    """Delete expired node states (respawn_at <= now) and return active node timestamps."""
    async with conn.execute(
        "SELECT node_id, collected_at, respawn_at FROM material_node_states WHERE material_key = ?",
        (canonical_key,),
    ) as cursor:
        rows = await cursor.fetchall()

    expired_ids: list[str] = []
    active: dict[str, tuple[datetime, datetime]] = {}
    for row in rows:
        nid = str(row["node_id"])
        collected_dt = _parse_utc(str(row["collected_at"]))
        respawn_dt = _parse_utc(str(row["respawn_at"]))
        if respawn_dt <= now_dt:
            expired_ids.append(nid)
        else:
            active[nid] = (collected_dt, respawn_dt)

    if expired_ids:
        await conn.executemany(
            "DELETE FROM material_node_states WHERE material_key = ? AND node_id = ?",
            [(canonical_key, nid) for nid in expired_ids],
        )

    return active


async def _reconcile_grouped_timer(
    conn: aiosqlite.Connection,
    canonical_key: str,
    entry: MaterialSpawnEntry,
    now_dt: datetime,
    *,
    delete_if_empty: bool = False,
    create_if_missing: bool = True,
) -> TimerResponse | None:
    """Reconcile the single grouped respawn_timers row for canonical_key from active node states."""
    async with conn.execute(
        "SELECT node_id, collected_at, respawn_at FROM material_node_states WHERE material_key = ?",
        (canonical_key,),
    ) as cursor:
        rows = await cursor.fetchall()

    active_pairs: list[tuple[datetime, datetime]] = []
    for row in rows:
        collected_dt = _parse_utc(str(row["collected_at"]))
        respawn_dt = _parse_utc(str(row["respawn_at"]))
        if respawn_dt > now_dt:
            active_pairs.append((collected_dt, respawn_dt))

    if not active_pairs:
        if delete_if_empty:
            await conn.execute(
                "DELETE FROM respawn_timers WHERE material_key = ?",
                (canonical_key,),
            )
        return None

    min_collected = min(c for c, _ in active_pairs)
    min_respawn = min(r for _, r in active_pairs)
    active_count = len(active_pairs)
    started_iso = _to_utc_iso(min_collected)
    expires_iso = _to_utc_iso(min_respawn)

    async with conn.execute(
        "SELECT id FROM respawn_timers WHERE material_key = ? ORDER BY id ASC LIMIT 1",
        (canonical_key,),
    ) as cursor:
        existing = await cursor.fetchone()

    if existing is not None:
        timer_id = int(existing["id"])
        await conn.execute(
            """
            UPDATE respawn_timers
            SET label = ?, category = ?, duration_seconds = ?,
                started_at = ?, expires_at = ?, harvested_count = ?
            WHERE id = ?
            """,
            (
                entry.material_name,
                entry.category,
                entry.respawn_seconds,
                started_iso,
                expires_iso,
                active_count,
                timer_id,
            ),
        )
    else:
        if not create_if_missing:
            return None
        async with conn.execute(
            """
            INSERT INTO respawn_timers (
                label, category, duration_seconds, started_at, expires_at,
                material_key, harvested_count
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.material_name,
                entry.category,
                entry.respawn_seconds,
                started_iso,
                expires_iso,
                canonical_key,
                active_count,
            ),
        ) as cursor:
            timer_id = int(cursor.lastrowid)

    return await get_timer_by_id(conn, timer_id)


def _build_overlay_response(
    entry: MaterialSpawnEntry,
    active_nodes: dict[str, tuple[datetime, datetime]],
    active_timer: TimerResponse | None,
) -> MaterialOverlayResponse:
    nodes: list[MaterialSpawnNode] = []
    collected_count = 0

    for node in entry.nodes:
        state = active_nodes.get(node.node_id)
        if state is not None:
            collected_count += 1
            nodes.append(
                MaterialSpawnNode(
                    node_id=node.node_id,
                    material_key=entry.material_key,
                    x=node.x,
                    y=node.y,
                    region=node.region,
                    description=node.description,
                    collected=True,
                    collected_at=state[0],
                    respawn_at=state[1],
                )
            )
        else:
            nodes.append(
                MaterialSpawnNode(
                    node_id=node.node_id,
                    material_key=entry.material_key,
                    x=node.x,
                    y=node.y,
                    region=node.region,
                    description=node.description,
                    collected=False,
                    collected_at=None,
                    respawn_at=None,
                )
            )

    total_count = len(nodes)
    remaining_count = max(0, total_count - collected_count)
    return MaterialOverlayResponse(
        material_key=entry.material_key,
        material_name=entry.material_name,
        category=entry.category,
        respawn_seconds=entry.respawn_seconds,
        total_count=total_count,
        remaining_count=remaining_count,
        collected_count=collected_count,
        active_timer=active_timer,
        nodes=nodes,
    )


async def reconcile_all_grouped_timers(
    conn: aiosqlite.Connection,
    *,
    now: datetime | None = None,
    data_dir: Path = DATA_DIR,
) -> None:
    """Purge expired material_node_states and reconcile all grouped respawn_timers rows."""
    now_dt = _utc_now(now)
    async with get_connection_lock(conn):
        async with conn.execute(
            """
            SELECT DISTINCT material_key FROM respawn_timers
            WHERE material_key IS NOT NULL
            UNION
            SELECT DISTINCT material_key FROM material_node_states
            """
        ) as cursor:
            key_rows = await cursor.fetchall()

        if not key_rows:
            return

        spawns, _ = _load_spawns_bundle(data_dir)
        for row in key_rows:
            mat_key = str(row[0]).strip().lower()
            await _purge_and_fetch_active_nodes(conn, mat_key, now_dt)
            entry = spawns.get(mat_key)
            if entry is None:
                # Unknown material key with no remaining active nodes: clean up expired timer rows
                async with conn.execute(
                    "SELECT COUNT(*) FROM material_node_states WHERE material_key = ?",
                    (mat_key,),
                ) as count_cursor:
                    remaining = int((await count_cursor.fetchone())[0])
                if remaining == 0:
                    await conn.execute(
                        "DELETE FROM respawn_timers WHERE material_key = ?",
                        (mat_key,),
                    )
                continue
            await _reconcile_grouped_timer(
                conn,
                entry.material_key,
                entry,
                now_dt,
                delete_if_empty=False,
                create_if_missing=False,
            )
        await conn.commit()


async def _sync_active_builds_progress(
    conn: aiosqlite.Connection,
    canonical_key: str,
    delta: int,
    now_dt: datetime,
    *,
    target_build_ids: set[int] | None = None,
) -> list[int]:
    """Update matching active character_builds progress by +1 (clamped < required) or -1 (>= 0)."""
    if delta < 0 and target_build_ids is not None:
        if not target_build_ids:
            return []
        placeholders = ",".join("?" for _ in target_build_ids)
        async with conn.execute(
            f"SELECT * FROM character_builds WHERE id IN ({placeholders}) ORDER BY id ASC",
            tuple(sorted(target_build_ids)),
        ) as cursor:
            rows = await cursor.fetchall()
    else:
        async with conn.execute(
            "SELECT * FROM character_builds WHERE completed = 0 ORDER BY id ASC"
        ) as cursor:
            rows = await cursor.fetchall()

    now_iso = _to_utc_iso(now_dt)
    updated_ids: list[int] = []

    for row in rows:
        char = get_character_full_or_none(str(row["character_key"]))
        if char is None:
            continue
        if char.specialty_key != canonical_key and char.boss_drop_key != canonical_key:
            continue

        progress_raw = json.loads(row["progress_json"] or "{}")
        progress: dict[str, int] = {
            str(k): max(0, int(v)) for k, v in progress_raw.items()
        }
        current = max(0, int(progress.get(canonical_key, 0)))

        if delta > 0:
            computed = compute_ascension_materials(
                char,
                current_level=int(row["current_level"]),
                current_ascended=bool(row["current_ascended"]),
                target_level=int(row["target_level"]),
                normal_current=int(row["normal_current"]),
                normal_target=int(row["normal_target"]),
                skill_current=int(row["skill_current"]),
                skill_target=int(row["skill_target"]),
                burst_current=int(row["burst_current"]),
                burst_target=int(row["burst_target"]),
                progress=progress,
            )
            req = 0
            for item in computed.core_materials:
                if item.key == canonical_key:
                    req = item.required
                    break
            if current >= req:
                continue
            new_val = current + 1
        else:
            new_val = max(0, current - 1)
            if new_val == current:
                continue

        progress[canonical_key] = new_val
        build_id = int(row["id"])
        await conn.execute(
            "UPDATE character_builds SET progress_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(progress), now_iso, build_id),
        )
        updated_ids.append(build_id)

    return updated_ids


async def get_material_overlay(
    conn: aiosqlite.Connection,
    material_key: str,
    *,
    now: datetime | None = None,
    data_dir: Path = DATA_DIR,
) -> MaterialOverlayResponse:
    entry = get_material_entry(material_key, data_dir)
    now_dt = _utc_now(now)

    async with get_connection_lock(conn):
        active_nodes = await _purge_and_fetch_active_nodes(conn, entry.material_key, now_dt)
        active_timer = await _reconcile_grouped_timer(
            conn,
            entry.material_key,
            entry,
            now_dt,
            delete_if_empty=False,
            create_if_missing=False,
        )
        await conn.commit()

    return _build_overlay_response(entry, active_nodes, active_timer)


async def collect_material_node(
    conn: aiosqlite.Connection,
    material_key: str,
    node_id: str,
    *,
    now: datetime | None = None,
    data_dir: Path = DATA_DIR,
) -> MaterialNodeActionResponse:
    entry = get_material_entry(material_key, data_dir)
    if node_id not in entry.nodes_by_id:
        raise UnknownMaterialNodeError(
            f"Node '{node_id}' does not exist for material '{entry.material_key}'."
        )

    now_dt = _utc_now(now)
    async with get_connection_lock(conn):
        active_nodes = await _purge_and_fetch_active_nodes(conn, entry.material_key, now_dt)

        if node_id in active_nodes:
            active_timer = await _reconcile_grouped_timer(
                conn,
                entry.material_key,
                entry,
                now_dt,
                delete_if_empty=False,
            )
            await conn.commit()
            overlay = _build_overlay_response(entry, active_nodes, active_timer)
            target_node = next(n for n in overlay.nodes if n.node_id == node_id)
            return MaterialNodeActionResponse(
                node=target_node,
                overlay=overlay,
                timer=active_timer,
                updated_build_ids=[],
                already_collected=True,
            )

        updated_build_ids = await _sync_active_builds_progress(
            conn,
            entry.material_key,
            delta=1,
            now_dt=now_dt,
        )
        respawn_dt = now_dt + timedelta(seconds=entry.respawn_seconds)
        await conn.execute(
            """
            INSERT OR REPLACE INTO material_node_states (
                material_key, node_id, collected_at, respawn_at, credited_builds_json
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                entry.material_key,
                node_id,
                _to_utc_iso(now_dt),
                _to_utc_iso(respawn_dt),
                json.dumps(updated_build_ids),
            ),
        )
        active_nodes[node_id] = (now_dt, respawn_dt)

        active_timer = await _reconcile_grouped_timer(
            conn,
            entry.material_key,
            entry,
            now_dt,
            delete_if_empty=False,
        )
        await conn.commit()

    overlay = _build_overlay_response(entry, active_nodes, active_timer)
    target_node = next(n for n in overlay.nodes if n.node_id == node_id)
    return MaterialNodeActionResponse(
        node=target_node,
        overlay=overlay,
        timer=active_timer,
        updated_build_ids=updated_build_ids,
        already_collected=False,
    )


async def uncollect_material_node(
    conn: aiosqlite.Connection,
    material_key: str,
    node_id: str,
    *,
    now: datetime | None = None,
    data_dir: Path = DATA_DIR,
) -> MaterialNodeActionResponse:
    entry = get_material_entry(material_key, data_dir)
    if node_id not in entry.nodes_by_id:
        raise UnknownMaterialNodeError(
            f"Node '{node_id}' does not exist for material '{entry.material_key}'."
        )

    now_dt = _utc_now(now)
    async with get_connection_lock(conn):
        active_nodes = await _purge_and_fetch_active_nodes(conn, entry.material_key, now_dt)

        was_active = node_id in active_nodes
        credited_build_ids: set[int] = set()
        if was_active:
            async with conn.execute(
                """
                SELECT credited_builds_json FROM material_node_states
                WHERE material_key = ? AND node_id = ?
                """,
                (entry.material_key, node_id),
            ) as state_cursor:
                state_row = await state_cursor.fetchone()
            if state_row is not None and state_row["credited_builds_json"]:
                try:
                    raw_ids = json.loads(str(state_row["credited_builds_json"]))
                    if isinstance(raw_ids, list):
                        credited_build_ids = {int(bid) for bid in raw_ids}
                except (ValueError, TypeError):
                    credited_build_ids = set()

        async with conn.execute(
            "DELETE FROM material_node_states WHERE material_key = ? AND node_id = ?",
            (entry.material_key, node_id),
        ) as cursor:
            deleted = cursor.rowcount > 0
        active_nodes.pop(node_id, None)

        updated_build_ids: list[int] = []
        if deleted and was_active and credited_build_ids:
            updated_build_ids = await _sync_active_builds_progress(
                conn,
                entry.material_key,
                delta=-1,
                now_dt=now_dt,
                target_build_ids=credited_build_ids,
            )

        active_timer = await _reconcile_grouped_timer(
            conn,
            entry.material_key,
            entry,
            now_dt,
            delete_if_empty=True,
            create_if_missing=False,
        )
        await conn.commit()

    overlay = _build_overlay_response(entry, active_nodes, active_timer)
    target_node = next(n for n in overlay.nodes if n.node_id == node_id)
    return MaterialNodeActionResponse(
        node=target_node,
        overlay=overlay,
        timer=active_timer,
        updated_build_ids=updated_build_ids,
        already_collected=False,
    )
