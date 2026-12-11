import { describe, expect, it } from "vitest";
import {
  buildGreedyMaterialRoute,
  buildOrderedPinRoute,
  findNearestUncollectedNode,
  getCompassDirection,
} from "../lib/routePlanner";
import type { MapPinResponse, MaterialSpawnNode } from "../types/api";

function makePin(
  id: number,
  x: number,
  y: number,
  routeOrder: number | null,
  collected = false
): MapPinResponse {
  return {
    id,
    title: `Pin ${id}`,
    category: "custom",
    region: "Mondstadt",
    x,
    y,
    notes: "",
    collected,
    is_custom: true,
    route_order: routeOrder,
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
  };
}

function makeSpawn(
  nodeId: string,
  x: number,
  y: number,
  collected = false
): MaterialSpawnNode {
  return {
    node_id: nodeId,
    material_key: "violetgrass",
    x,
    y,
    region: "Liyue",
    description: "",
    collected,
    collected_at: null,
    respawn_at: null,
  };
}

describe("routePlanner", () => {
  it("maps deltas to 8-way compass directions accurately", () => {
    expect(getCompassDirection(0, 100)).toBe("N");
    expect(getCompassDirection(100, 100)).toBe("NE");
    expect(getCompassDirection(100, 0)).toBe("E");
    expect(getCompassDirection(100, -100)).toBe("SE");
    expect(getCompassDirection(0, -100)).toBe("S");
    expect(getCompassDirection(-100, -100)).toBe("SW");
    expect(getCompassDirection(-100, 0)).toBe("W");
    expect(getCompassDirection(-100, 100)).toBe("NW");
  });

  it("orders numbered pins ascending and skips collected pins by default", () => {
    const pins = [
      makePin(1, 0, 0, 3, false),
      makePin(2, 10, 10, 1, false),
      makePin(3, 20, 20, 2, true),
      makePin(4, 30, 30, null, false),
    ];
    const activeRoute = buildOrderedPinRoute(pins);
    expect(activeRoute.map((w) => w.id)).toEqual(["pin:2", "pin:1"]);

    const fullRoute = buildOrderedPinRoute(pins, true);
    expect(fullRoute.map((w) => w.id)).toEqual(["pin:2", "pin:3", "pin:1"]);
  });

  it("builds a greedy nearest-neighbor route from live player position", () => {
    const nodes = [
      makeSpawn("far", 500, 500),
      makeSpawn("mid", 120, 0),
      makeSpawn("near", 20, 0),
      makeSpawn("done", 5, 0, true),
    ];
    const route = buildGreedyMaterialRoute(nodes, { x: 0, y: 0 });
    expect(route.map((w) => w.id)).toEqual(["near", "mid", "far"]);
  });

  it("handles empty or all-collected material nodes gracefully", () => {
    expect(buildGreedyMaterialRoute([], null)).toEqual([]);
    expect(
      buildGreedyMaterialRoute([makeSpawn("a", 10, 10, true)], { x: 0, y: 0 })
    ).toEqual([]);
    expect(
      findNearestUncollectedNode([makeSpawn("a", 10, 10, true)], { x: 0, y: 0 })
    ).toBeNull();
  });

  it("finds the nearest uncollected node with distance and direction", () => {
    const nodes = [
      makeSpawn("a", 100, 0),
      makeSpawn("b", 30, 40),
      makeSpawn("c", 10, 0, true),
    ];
    const nearest = findNearestUncollectedNode(nodes, { x: 0, y: 0 });
    expect(nearest).not.toBeNull();
    expect(nearest?.node.node_id).toBe("b");
    expect(nearest?.distance).toBe(50);
    expect(nearest?.direction).toBe("NE");
  });
});
