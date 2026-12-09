"""Official Teyvat exploration layers (Waypoints, Domains, Oculi, Shrines, Chests)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from app.db import get_connection_lock
from app.schemas.map import (
    ExplorationLayerKey,
    ExplorationLayerNode,
    ExplorationLayerResponse,
    ExplorationLayerSummary,
    ExplorationNodeToggleResponse,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LAYERS_CACHE_PATH = BACKEND_ROOT / "data" / "user" / "map" / "exploration_layers.json"

LAYER_ORDER: tuple[tuple[ExplorationLayerKey, str], ...] = (
    ("waypoints", "Waypoints & Statues"),
    ("domains", "Domains"),
    ("oculi", "Oculi"),
    ("shrines", "Shrines of Depths"),
    ("chests", "Chests"),
)

VALID_LAYER_KEYS: frozenset[str] = frozenset(k for k, _ in LAYER_ORDER)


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


_CACHE_STATE: dict[str, tuple[float, dict[ExplorationLayerKey, CachedLayerEntry]]] = {}


def _empty_layers() -> dict[ExplorationLayerKey, CachedLayerEntry]:
    return {
        key: CachedLayerEntry(
            layer_key=key,
            label=label,
            nodes=(),
            node_ids=frozenset(),
        )
        for key, label in LAYER_ORDER
    }


def load_exploration_layers(
    cache_path: Path = DEFAULT_LAYERS_CACHE_PATH,
) -> dict[ExplorationLayerKey, CachedLayerEntry]:
    """Load calibrated exploration layers from local JSON cache (empty fallback if absent)."""
    if not cache_path.exists():
        return _empty_layers()

    path_key = str(cache_path.resolve())
    mtime = cache_path.stat().st_mtime
    cached = _CACHE_STATE.get(path_key)
    if cached is not None and cached[0] == mtime:
        return cached[1]

    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    raw_layers = raw.get("layers", {}) if isinstance(raw, dict) else {}

    result: dict[ExplorationLayerKey, CachedLayerEntry] = {}
    for layer_key, default_label in LAYER_ORDER:
        entry_raw = raw_layers.get(layer_key, {})
        label = str(entry_raw.get("label") or default_label)
        nodes_raw = entry_raw.get("nodes", [])
        nodes = tuple(
            CachedLayerNode(
                node_id=str(item["node_id"]),
                subtype=str(item["subtype"]),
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

    _CACHE_STATE[path_key] = (mtime, result)
    return result


def _validate_layer_key(layer_key: str) -> ExplorationLayerKey:
    norm = layer_key.strip().lower()
    if norm not in VALID_LAYER_KEYS:
        raise UnknownExplorationLayerError(f"Unknown exploration layer '{layer_key}'.")
    return norm  # type: ignore[return-value]


async def list_layer_summaries(
    conn: aiosqlite.Connection,
    *,
    cache_path: Path = DEFAULT_LAYERS_CACHE_PATH,
) -> list[ExplorationLayerSummary]:
    layers = load_exploration_layers(cache_path)
    counts: dict[str, int] = {}
    async with conn.execute(
        "SELECT layer_key, COUNT(*) AS cnt FROM exploration_node_states GROUP BY layer_key"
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
        for layer_key, _ in LAYER_ORDER
    ]


async def get_layer(
    conn: aiosqlite.Connection,
    layer_key: str,
    *,
    cache_path: Path = DEFAULT_LAYERS_CACHE_PATH,
) -> ExplorationLayerResponse:
    canonical = _validate_layer_key(layer_key)
    entry = load_exploration_layers(cache_path)[canonical]

    async with conn.execute(
        "SELECT node_id FROM exploration_node_states WHERE layer_key = ?",
        (canonical,),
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
    cache_path: Path = DEFAULT_LAYERS_CACHE_PATH,
) -> ExplorationNodeToggleResponse:
    canonical = _validate_layer_key(layer_key)
    entry = load_exploration_layers(cache_path)[canonical]
    if node_id not in entry.node_ids:
        raise UnknownExplorationNodeError(
            f"Node '{node_id}' does not exist in layer '{canonical}'."
        )

    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    async with get_connection_lock(conn):
        if collected:
            await conn.execute(
                """
                INSERT OR REPLACE INTO exploration_node_states (
                    layer_key, node_id, collected_at
                )
                VALUES (?, ?, ?)
                """,
                (canonical, node_id, now_iso),
            )
        else:
            await conn.execute(
                "DELETE FROM exploration_node_states WHERE layer_key = ? AND node_id = ?",
                (canonical, node_id),
            )
        await conn.commit()

        async with conn.execute(
            "SELECT COUNT(*) FROM exploration_node_states WHERE layer_key = ?",
            (canonical,),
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
