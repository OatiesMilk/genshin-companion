import type {
  MapPinResponse,
  MaterialSpawnNode,
  PlayerPosition,
} from "../types/api";

export type CompassDirection = "N" | "NE" | "E" | "SE" | "S" | "SW" | "W" | "NW";

export interface RouteWaypoint {
  id: string;
  x: number;
  y: number;
  label: string;
  collected: boolean;
}

export interface NearestNodeResult<T extends { x: number; y: number }> {
  node: T;
  distance: number;
  direction: CompassDirection;
}

/**
 * Convert a delta (dx East+, dy North+) into an 8-way compass direction.
 * Note: Teyvat world coordinates use +x = East, +y = North.
 */
export function getCompassDirection(dx: number, dy: number): CompassDirection {
  const angleDeg = ((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360;
  const dirs: CompassDirection[] = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
  const idx = Math.round(angleDeg / 45) % 8;
  return dirs[idx];
}

/**
 * Build an ordered route from custom pins that have a numeric route_order.
 * By default skips already-collected pins so the path guides you through remaining stops.
 */
export function buildOrderedPinRoute(
  pins: MapPinResponse[],
  includeCollected = false
): RouteWaypoint[] {
  return pins
    .filter(
      (pin) =>
        pin.route_order !== null &&
        Number.isFinite(pin.route_order) &&
        (includeCollected || !pin.collected)
    )
    .sort((a, b) => {
      const orderDiff = (a.route_order ?? 0) - (b.route_order ?? 0);
      if (orderDiff !== 0) return orderDiff;
      return a.id - b.id;
    })
    .map((pin) => ({
      id: `pin:${pin.id}`,
      x: pin.x,
      y: pin.y,
      label: pin.title,
      collected: pin.collected,
    }));
}

/**
 * Build a clean nearest-neighbor farming route through uncollected material spawn nodes.
 * Starts from the live player position when available, otherwise from the northwest-most node.
 */
export function buildGreedyMaterialRoute(
  nodes: MaterialSpawnNode[],
  startPos: Pick<PlayerPosition, "x" | "y"> | null
): RouteWaypoint[] {
  const remaining = nodes.filter((node) => !node.collected);
  if (remaining.length === 0) return [];

  const pool = [...remaining];
  const ordered: MaterialSpawnNode[] = [];

  let curX: number;
  let curY: number;

  if (startPos) {
    curX = startPos.x;
    curY = startPos.y;
  } else {
    // Pick northwest-most node (lowest x, highest y) as a consistent deterministic start
    pool.sort((a, b) => a.x - b.x || b.y - a.y || a.node_id.localeCompare(b.node_id));
    const first = pool.shift()!;
    ordered.push(first);
    curX = first.x;
    curY = first.y;
  }

  while (pool.length > 0) {
    let bestIdx = 0;
    let bestDistSq = Number.POSITIVE_INFINITY;
    for (let i = 0; i < pool.length; i += 1) {
      const dx = pool[i].x - curX;
      const dy = pool[i].y - curY;
      const distSq = dx * dx + dy * dy;
      if (distSq < bestDistSq) {
        bestDistSq = distSq;
        bestIdx = i;
      }
    }
    const [next] = pool.splice(bestIdx, 1);
    ordered.push(next);
    curX = next.x;
    curY = next.y;
  }

  return ordered.map((node) => ({
    id: node.node_id,
    x: node.x,
    y: node.y,
    label: node.region,
    collected: node.collected,
  }));
}

/**
 * Find the nearest uncollected material spawn node relative to the player's live world position.
 */
export function findNearestUncollectedNode(
  nodes: MaterialSpawnNode[],
  playerPos: Pick<PlayerPosition, "x" | "y"> | null
): NearestNodeResult<MaterialSpawnNode> | null {
  const uncollected = nodes.filter((n) => !n.collected);
  if (uncollected.length === 0) return null;

  if (!playerPos) {
    return {
      node: uncollected[0],
      distance: 0,
      direction: "N",
    };
  }

  let best = uncollected[0];
  let bestDist = Math.hypot(best.x - playerPos.x, best.y - playerPos.y);
  for (let i = 1; i < uncollected.length; i += 1) {
    const candidate = uncollected[i];
    const dist = Math.hypot(
      candidate.x - playerPos.x,
      candidate.y - playerPos.y
    );
    if (dist < bestDist) {
      best = candidate;
      bestDist = dist;
    }
  }

  return {
    node: best,
    distance: Math.round(bestDist),
    direction: getCompassDirection(best.x - playerPos.x, best.y - playerPos.y),
  };
}
