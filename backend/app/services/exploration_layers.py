"""Teyvat and sub-map exploration layers (Waypoints, Domains, Oculi, Shrines, Chests)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from app.db import get_connection_lock
from app.paths import MAP_ASSETS_IO_LOCK, get_map_user_dir
from app.schemas.map import (
    ExplorationLayerKey,
    ExplorationLayerNode,
    ExplorationLayerResponse,
    ExplorationLayerSummary,
    ExplorationNodeToggleResponse,
    SubMapKey,
)
from app.services import submaps as submaps_service

DEFAULT_LAYERS_CACHE_PATH = get_map_user_dir() / "exploration_layers.json"

LAYER_ORDER: tuple[tuple[ExplorationLayerKey, str], ...] = (
    ("waypoints", "Waypoints & Statues"),
    ("domains", "Domains"),
    ("oculi", "Oculi"),
    ("shrines", "Shrines of Depths"),
    ("chests", "Chests"),
)

SUBMAP_LAYER_ORDER: tuple[tuple[ExplorationLayerKey, str], ...] = LAYER_ORDER + (
    ("collectibles", "Collectibles"),
)

VALID_LAYER_KEYS: frozenset[str] = frozenset(k for k, _ in SUBMAP_LAYER_ORDER)


class UnknownExplorationLayerError(KeyError):
    """Raised when a requested exploration layer key is invalid."""


class UnknownExplorationNodeError(KeyError):
    """Raised when a node_id does not exist in the requested exploration layer."""


@dataclass(frozen=True)
class CachedLayerNode:
    node_id: str
    subtype: str
    x: float
    y: float


@dataclass(frozen=True)
class CachedLayerEntry:
    layer_key: ExplorationLayerKey
    label: str
    nodes: tuple[CachedLayerNode, ...]
    node_ids: frozenset[str]


_CACHE_STATE: dict[
    tuple[str, SubMapKey],
    tuple[float, dict[ExplorationLayerKey, CachedLayerEntry]],
] = {}


def _layer_order_for_map(map_key: SubMapKey) -> tuple[tuple[ExplorationLayerKey, str], ...]:
    return LAYER_ORDER if map_key == "teyvat" else SUBMAP_LAYER_ORDER


def resolve_layers_cache_path(
    map_key: SubMapKey = "teyvat",
    *,
    submaps_dir: Path | None = None,
) -> Path:
    if map_key == "teyvat":
        return DEFAULT_LAYERS_CACHE_PATH
    base_dir = submaps_dir if submaps_dir is not None else submaps_service.DEFAULT_SUBMAPS_DIR
    return submaps_service.resolve_submap_layers_path(map_key, submaps_dir=base_dir)


def _empty_layers(map_key: SubMapKey = "teyvat") -> dict[ExplorationLayerKey, CachedLayerEntry]:
    return {
        key: CachedLayerEntry(
            layer_key=key,
            label=label,
            nodes=(),
            node_ids=frozenset(),
        )
        for key, label in _layer_order_for_map(map_key)
    }


def load_exploration_layers(
    cache_path: Path | None = None,
    *,
    map_key: SubMapKey = "teyvat",
    submaps_dir: Path | None = None,
) -> dict[ExplorationLayerKey, CachedLayerEntry]:
    """Load calibrated exploration layers from local JSON cache (empty fallback if absent)."""
    canonical_map = submaps_service.validate_submap_key(map_key)
    resolved_path = (
        cache_path
        if cache_path is not None
        else resolve_layers_cache_path(canonical_map, submaps_dir=submaps_dir)
    )
    if not resolved_path.exists():
        return _empty_layers(canonical_map)

    cache_key = (str(resolved_path.resolve()), canonical_map)
    with MAP_ASSETS_IO_LOCK:
        if not resolved_path.exists():
            return _empty_layers(canonical_map)
        mtime = resolved_path.stat().st_mtime
        cached = _CACHE_STATE.get(cache_key)
        if cached is not None and cached[0] == mtime:
            return cached[1]

        raw = json.loads(resolved_path.read_text(encoding="utf-8"))
        raw_layers = raw.get("layers", {}) if isinstance(raw, dict) else {}

        result: dict[ExplorationLayerKey, CachedLayerEntry] = {}
        for layer_key, default_label in _layer_order_for_map(canonical_map):
            entry_raw = raw_layers.get(layer_key, {})
            label = str(entry_raw.get("label") or default_label)
            nodes_raw = entry_raw.get("nodes", [])
            nodes = tuple(
                CachedLayerNode(
                    node_id=str(item["node_id"]),
                    subtype=str(item["subtype"]).replace("\xa0", " "),
                    x=float(item["x"]),
                    y=float(item["y"]),
                )
                for item in nodes_raw
                if isinstance(item, dict) and "node_id" in item
            )
            result[layer_key] = CachedLayerEntry(
                layer_key=layer_key,
                label=label,
                nodes=nodes,
                node_ids=frozenset(n.node_id for n in nodes),
            )

        _CACHE_STATE[cache_key] = (mtime, result)
        return result


def _validate_layer_key(layer_key: str, *, map_key: SubMapKey = "teyvat") -> ExplorationLayerKey:
    norm = layer_key.strip().lower()
    valid_for_map = {k for k, _ in _layer_order_for_map(map_key)}
    if norm not in valid_for_map:
        raise UnknownExplorationLayerError(f"Unknown exploration layer '{layer_key}'.")
    return norm  # type: ignore[return-value]


async def list_layer_summaries(
    conn: aiosqlite.Connection,
    *,
    map_key: str = "teyvat",
    cache_path: Path | None = None,
    submaps_dir: Path | None = None,
) -> list[ExplorationLayerSummary]:
    canonical_map = submaps_service.validate_submap_key(map_key)
    layers = load_exploration_layers(
        cache_path,
        map_key=canonical_map,
        submaps_dir=submaps_dir,
    )
    counts: dict[str, int] = {}
    async with conn.execute(
        "SELECT layer_key, COUNT(*) AS cnt FROM exploration_node_states "
        "WHERE map_key = ? GROUP BY layer_key",
        (canonical_map,),
    ) as cursor:
        for row in await cursor.fetchall():
            counts[str(row["layer_key"])] = int(row["cnt"])

    return [
        ExplorationLayerSummary(
            layer_key=layer_key,
            label=layers[layer_key].label,
            total_count=len(layers[layer_key].nodes),
            collected_count=min(len(layers[layer_key].nodes), counts.get(layer_key, 0)),
        )
        for layer_key, _ in _layer_order_for_map(canonical_map)
    ]


async def get_layer(
    conn: aiosqlite.Connection,
    layer_key: str,
    *,
    map_key: str = "teyvat",
    cache_path: Path | None = None,
    submaps_dir: Path | None = None,
) -> ExplorationLayerResponse:
    canonical_map = submaps_service.validate_submap_key(map_key)
    canonical = _validate_layer_key(layer_key, map_key=canonical_map)
    entry = load_exploration_layers(
        cache_path,
        map_key=canonical_map,
        submaps_dir=submaps_dir,
    )[canonical]

    async with conn.execute(
        "SELECT node_id FROM exploration_node_states WHERE layer_key = ? AND map_key = ?",
        (canonical, canonical_map),
    ) as cursor:
        collected_ids = {str(row["node_id"]) for row in await cursor.fetchall()}

    nodes = [
        ExplorationLayerNode(
            node_id=n.node_id,
            layer_key=canonical,
            subtype=n.subtype,
            x=n.x,
            y=n.y,
            collected=n.node_id in collected_ids,
        )
        for n in entry.nodes
    ]
    collected_count = sum(1 for n in nodes if n.collected)
    return ExplorationLayerResponse(
        layer_key=canonical,
        label=entry.label,
        total_count=len(nodes),
        collected_count=collected_count,
        nodes=nodes,
    )


async def set_node_collected(
    conn: aiosqlite.Connection,
    layer_key: str,
    node_id: str,
    *,
    collected: bool,
    map_key: str = "teyvat",
    cache_path: Path | None = None,
    submaps_dir: Path | None = None,
) -> ExplorationNodeToggleResponse:
    canonical_map = submaps_service.validate_submap_key(map_key)
    canonical = _validate_layer_key(layer_key, map_key=canonical_map)
    entry = load_exploration_layers(
        cache_path,
        map_key=canonical_map,
        submaps_dir=submaps_dir,
    )[canonical]
    if node_id not in entry.node_ids:
        raise UnknownExplorationNodeError(
            f"Node '{node_id}' does not exist in layer '{canonical}' for map '{canonical_map}'."
        )

    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    async with get_connection_lock(conn):
        if collected:
            await conn.execute(
                """
                INSERT OR REPLACE INTO exploration_node_states (
                    layer_key, node_id, collected_at, map_key
                )
                VALUES (?, ?, ?, ?)
                """,
                (canonical, node_id, now_iso, canonical_map),
            )
        else:
            await conn.execute(
                "DELETE FROM exploration_node_states "
                "WHERE layer_key = ? AND node_id = ? AND map_key = ?",
                (canonical, node_id, canonical_map),
            )
        await conn.commit()

        async with conn.execute(
            "SELECT COUNT(*) FROM exploration_node_states WHERE layer_key = ? AND map_key = ?",
            (canonical, canonical_map),
        ) as cursor:
            row = await cursor.fetchone()
            collected_count = int(row[0]) if row is not None else 0

    return ExplorationNodeToggleResponse(
        layer_key=canonical,
        node_id=node_id,
        collected=collected,
        collected_count=min(len(entry.nodes), collected_count),
        total_count=len(entry.nodes),
    )
