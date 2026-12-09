import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../lib/api";
import {
  boundsIntersect,
  filterPinsForSubmap,
  findNearbyUndergroundFloors,
  findVisibleUndergroundFloors,
  getSubmapDisplayMeta,
  isMapConfigForActiveSubmap,
  isSubMapKey,
  resolveEffectiveFloorMode,
  shouldShowPlayerOnSubmap,
  SUBMAP_ORDER,
} from "../lib/submapHelpers";
import type {
  MapPinResponse,
  PlayerPosition,
  SubMapInfo,
  SubMapKey,
  TrackerStatusResponse,
  UndergroundFloorOverlay,
  UndergroundFloorsResponse,
  WsEnvelope,
} from "../types/api";

function makeFloor(
  overrides: Partial<UndergroundFloorOverlay> & { floor_id: number }
): UndergroundFloorOverlay {
  const { floor_id, ...rest } = overrides;
  return {
    floor_id,
    group_id: 10,
    name: `Floor ${floor_id}`,
    short_name: `B${floor_id}`,
    region: "Sumeru",
    world_bounds: [-200, -1600, -50, -1450],
    lat_lng_bounds: [
      [-100, -12.5],
      [-90.625, -3.125],
    ],
    width: 300,
    height: 200,
    entrance_x: -125,
    entrance_y: -1525,
    image_url: `/api/map/underground/floors/${floor_id}/image`,
    has_local_image: true,
    ...rest,
  };
}

function makePin(overrides: Partial<MapPinResponse> = {}): MapPinResponse {
  return {
    id: 1,
    title: "Mondstadt Waypoint",
    category: "waypoint",
    region: "Mondstadt",
    x: 920,
    y: 1180,
    notes: "",
    collected: false,
    is_custom: false,
    route_order: null,
    created_at: "2026-12-09T12:00:00Z",
    updated_at: "2026-12-09T12:00:00Z",
    ...overrides,
  };
}

describe("Phase 2 sub-map display metadata & identifiers", () => {
  it("exposes all 5 canonical sub-maps with exact HoYoLAB IDs and native zoom bounds", () => {
    expect(SUBMAP_ORDER).toEqual([
      "teyvat",
      "enkanomiya",
      "chasm_underground",
      "sea_of_bygone_eras",
      "ancient_sacred_mountain",
    ]);

    expect(getSubmapDisplayMeta("teyvat")).toEqual({
      mapKey: "teyvat",
      mapId: 2,
      name: "Teyvat",
      shortLabel: "Teyvat",
      defaultMaxNativeZoom: 6,
    });
    expect(getSubmapDisplayMeta("enkanomiya")).toMatchObject({
      mapId: 7,
      name: "Enkanomiya",
      defaultMaxNativeZoom: 3,
    });
    expect(getSubmapDisplayMeta("chasm_underground")).toMatchObject({
      mapId: 9,
      name: "The Chasm: Underground Mines",
      defaultMaxNativeZoom: 3,
    });
    expect(getSubmapDisplayMeta("sea_of_bygone_eras")).toMatchObject({
      mapId: 34,
      name: "Sea of Bygone Eras",
      defaultMaxNativeZoom: 3,
    });
    expect(getSubmapDisplayMeta("ancient_sacred_mountain")).toMatchObject({
      mapId: 36,
      name: "Ancient Sacred Mountain",
      defaultMaxNativeZoom: 3,
    });

    expect(isSubMapKey("enkanomiya")).toBe(true);
    expect(isSubMapKey("invalid_region")).toBe(false);
    expect(isSubMapKey(null)).toBe(false);
  });
});

describe("Phase 2 underground floor auto & manual override resolution", () => {
  it("follows detectedUnderground in Auto mode (null override)", () => {
    expect(resolveEffectiveFloorMode(null, false)).toBe("surface");
    expect(resolveEffectiveFloorMode(null, true)).toBe("underground");
  });

  it("respects explicit manual Surface or Underground overrides", () => {
    expect(resolveEffectiveFloorMode("surface", true)).toBe("surface");
    expect(resolveEffectiveFloorMode("surface", false)).toBe("surface");
    expect(resolveEffectiveFloorMode("underground", false)).toBe("underground");
    expect(resolveEffectiveFloorMode("underground", true)).toBe("underground");
  });
});

describe("Phase 2 visible underground floor filtering, pinning, and capping", () => {
  it("intersects world bounds accurately", () => {
    expect(boundsIntersect([0, 0, 100, 100], [50, 50, 200, 200])).toBe(true);
    expect(boundsIntersect([0, 0, 100, 100], [101, 101, 200, 200])).toBe(false);
  });

  it("filters out uncached floors and caps general viewport overlays at <= 25", () => {
    const floors: UndergroundFloorOverlay[] = [
      makeFloor({
        floor_id: 999,
        has_local_image: false,
        world_bounds: [-50, -50, 50, 50],
      }),
    ];
    for (let i = 1; i <= 40; i += 1) {
      floors.push(
        makeFloor({
          floor_id: i,
          has_local_image: true,
          world_bounds: [i * 10 - 200, -100, i * 10 - 160, 100],
        })
      );
    }
    // Far-away floor outside viewport
    floors.push(
      makeFloor({
        floor_id: 888,
        has_local_image: true,
        world_bounds: [3000, 3000, 3200, 3200],
      })
    );

    const visible = findVisibleUndergroundFloors(
      floors,
      [-500, -500, 500, 500],
      null,
      null
    );

    expect(visible).toHaveLength(25);
    expect(visible.every((f) => f.has_local_image)).toBe(true);
    expect(visible.some((f) => f.floor_id === 999)).toBe(false);
    expect(visible.some((f) => f.floor_id === 888)).toBe(false);

    // Closest to viewport center (0, 0) comes first (floor_id 18 has center x = -18 + -180 + 180? wait center = i*10 - 180 => i=18 has center 0)
    expect(visible[0].floor_id).toBe(18);
  });

  it("isolates selectedFloorId or activeFloorId when cached", () => {
    const f1 = makeFloor({ floor_id: 101, world_bounds: [0, 0, 50, 50] });
    const f2 = makeFloor({
      floor_id: 102,
      world_bounds: [2000, 2000, 2100, 2100],
    });
    const uncached = makeFloor({
      floor_id: 103,
      has_local_image: false,
      world_bounds: [0, 0, 50, 50],
    });

    // Selected floor overrides activeFloorId and viewport
    expect(
      findVisibleUndergroundFloors(
        [f1, f2, uncached],
        [-100, -100, 100, 100],
        101,
        102
      ).map((f) => f.floor_id)
    ).toEqual([102]);

    // Active floor is isolated when no manual selection is pinned
    expect(
      findVisibleUndergroundFloors(
        [f1, f2, uncached],
        [-100, -100, 100, 100],
        102,
        null
      ).map((f) => f.floor_id)
    ).toEqual([102]);

    // Uncached selectedFloorId falls back cleanly without mounting broken image
    expect(
      findVisibleUndergroundFloors(
        [f1, f2, uncached],
        [-100, -100, 100, 100],
        null,
        103
      ).map((f) => f.floor_id)
    ).toEqual([101]);
  });

  it("finds nearby cached floors for dropdown options with fallback when viewport is empty", () => {
    const f1 = makeFloor({
      floor_id: 1,
      world_bounds: [1200, 1200, 1300, 1300],
    });
    const f2 = makeFloor({
      floor_id: 2,
      world_bounds: [-100, -100, 100, 100],
    });
    const uncached = makeFloor({
      floor_id: 3,
      has_local_image: false,
      world_bounds: [-50, -50, 50, 50],
    });

    const inView = findNearbyUndergroundFloors(
      [f1, f2, uncached],
      [-200, -200, 200, 200]
    );
    expect(inView.map((f) => f.floor_id)).toEqual([2]);

    const emptyViewFallback = findNearbyUndergroundFloors(
      [f1, f2, uncached],
      [-3500, -3500, -3400, -3400]
    );
    expect(emptyViewFallback.map((f) => f.floor_id)).toEqual([2, 1]);
  });
});

describe("Phase 2 pin & player sub-map isolation", () => {
  it("keeps Teyvat pins visible on teyvat and hides them on all non-Teyvat sub-maps", () => {
    const pins = [
      makePin({ id: 1, region: "Mondstadt" }),
      makePin({ id: 2, region: "Liyue" }),
    ];

    expect(filterPinsForSubmap(pins, "teyvat")).toHaveLength(2);
    const nonTeyvatKeys: SubMapKey[] = [
      "enkanomiya",
      "chasm_underground",
      "sea_of_bygone_eras",
      "ancient_sacred_mountain",
    ];
    for (const key of nonTeyvatKeys) {
      expect(filterPinsForSubmap(pins, key)).toEqual([]);
    }
    expect(pins).toHaveLength(2);
  });

  it("gates player marker rendering strictly on playerPosition.region === activeMapKey", () => {
    const teyvatPos: PlayerPosition = {
      x: 500,
      y: -300,
      angle: 90,
      confidence: 0.9,
      region: "teyvat",
      is_underground: true,
      active_floor_id: 97,
      active_floor_name: "The Mausoleum of King Deshret: Middle Level",
    };

    expect(shouldShowPlayerOnSubmap(null, "teyvat")).toBe(false);
    expect(shouldShowPlayerOnSubmap(teyvatPos, "teyvat")).toBe(true);
    expect(shouldShowPlayerOnSubmap(teyvatPos, "enkanomiya")).toBe(false);
    expect(
      shouldShowPlayerOnSubmap(
        { ...teyvatPos, region: "enkanomiya", is_underground: false },
        "enkanomiya"
      )
    ).toBe(true);
  });
});

describe("Phase 2 REST API client & WebSocket envelopes", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("requests sub-map catalogs, configs, layers, underground floors, and tracker switching", async () => {
    const mockSubmaps: SubMapInfo[] = [
      {
        map_key: "teyvat",
        map_id: 2,
        name: "Teyvat",
        short_label: "Teyvat",
        has_reference_map: true,
        has_hd_tiles: true,
        has_layers: true,
        has_underground_floors: true,
        reference_url: "/api/map/reference",
        tiles_url: "/api/map/tiles/{z}/{x}/{y}.png",
        max_zoom: 7,
        max_native_zoom: 6,
        world_min: -4096,
        world_max: 4096,
        map_scale: 1 / 16,
      },
    ];

    const mockFloors: UndergroundFloorsResponse = {
      map_key: "teyvat",
      total_count: 1,
      cached_image_count: 1,
      floors: [makeFloor({ floor_id: 97 })],
    };

    const mockStatus: TrackerStatusResponse = {
      running: true,
      mode: "mock",
      hz: 8,
      confidence_threshold: 0.55,
      monitor_index: 1,
      active_map_key: "enkanomiya",
      is_underground: false,
      active_floor_id: null,
      active_floor_name: null,
      last_position: null,
      fix_lost: false,
      last_error: null,
      started_at: "2026-12-09T12:00:00Z",
    };

    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/map/submaps") {
          return new Response(JSON.stringify(mockSubmaps), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url === "/api/map/submaps/enkanomiya/config") {
          return new Response(
            JSON.stringify({
              map_key: "enkanomiya",
              name: "Enkanomiya",
              has_reference_map: true,
              reference_url: "/api/map/submaps/enkanomiya/reference",
              tiles_url: "/api/map/submaps/enkanomiya/tiles/{z}/{x}/{y}.png",
              max_zoom: 6,
              max_native_zoom: 3,
              world_min: -4096,
              world_max: 4096,
              map_scale: 1 / 16,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url === "/api/map/submaps/enkanomiya/layers") {
          return new Response(
            JSON.stringify([
              {
                layer_key: "collectibles",
                label: "Collectibles",
                total_count: 59,
                collected_count: 1,
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url === "/api/map/submaps/enkanomiya/layers/collectibles") {
          return new Response(
            JSON.stringify({
              layer_key: "collectibles",
              label: "Collectibles",
              total_count: 1,
              collected_count: 0,
              nodes: [
                {
                  node_id: "enkanomiya_collectibles_1",
                  layer_key: "collectibles",
                  subtype: "Key Sigil I",
                  x: 100,
                  y: 200,
                  collected: false,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (
          url ===
            "/api/map/submaps/enkanomiya/layers/collectibles/nodes/enkanomiya_collectibles_1/collect" &&
          init?.method === "POST"
        ) {
          return new Response(
            JSON.stringify({
              layer_key: "collectibles",
              node_id: "enkanomiya_collectibles_1",
              collected: true,
              collected_count: 1,
              total_count: 1,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url === "/api/map/underground/floors?map_key=teyvat") {
          return new Response(JSON.stringify(mockFloors), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url === "/api/map/tracker/switch" && init?.method === "POST") {
          const parsed = JSON.parse(String(init.body)) as { map_key: string };
          if (parsed.map_key === "ancient_sacred_mountain") {
            return new Response(
              JSON.stringify({ detail: "Sub-map reference PNG missing" }),
              {
                status: 503,
                statusText: "Service Unavailable",
                headers: { "Content-Type": "application/json" },
              }
            );
          }
          return new Response(JSON.stringify(mockStatus), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("Not Found", { status: 404 });
      }
    );

    vi.stubGlobal("fetch", fetchMock);

    const submaps = await api.getSubmaps();
    expect(submaps[0].map_key).toBe("teyvat");

    const cfg = await api.getSubmapConfig("enkanomiya");
    expect(cfg.max_native_zoom).toBe(3);

    const summaries = await api.getSubmapExplorationLayers("enkanomiya");
    expect(summaries[0].layer_key).toBe("collectibles");

    const layer = await api.getSubmapExplorationLayer(
      "enkanomiya",
      "collectibles"
    );
    expect(layer.nodes[0].subtype).toBe("Key Sigil I");

    const toggled = await api.collectSubmapExplorationNode(
      "enkanomiya",
      "collectibles",
      "enkanomiya_collectibles_1"
    );
    expect(toggled.collected).toBe(true);

    const floorsRes = await api.getUndergroundFloors("teyvat");
    expect(floorsRes.floors).toHaveLength(1);

    const switched = await api.switchTrackerMap("enkanomiya");
    expect(switched.active_map_key).toBe("enkanomiya");

    await expect(
      api.switchTrackerMap("ancient_sacred_mountain")
    ).rejects.toThrow(ApiError);
  });

  it("parses extended underground fields on WS player_position & tracker_status frames", () => {
    const posFrame = JSON.parse(
      JSON.stringify({
        type: "player_position",
        payload: {
          x: -145,
          y: -1620,
          angle: 180,
          confidence: 0.87,
          region: "teyvat",
          stale: false,
          is_underground: true,
          active_floor_id: 97,
          active_floor_name: "The Mausoleum of King Deshret: Middle Level",
        },
      })
    ) as WsEnvelope;

    expect(posFrame.type).toBe("player_position");
    if (posFrame.type === "player_position") {
      expect(posFrame.payload.is_underground).toBe(true);
      expect(posFrame.payload.active_floor_id).toBe(97);
      expect(posFrame.payload.active_floor_name).toContain("Deshret");
    }
  });

  it("rejects mismatched region mapConfig so Teyvat never renders beneath Enkanomiya after a failed config fetch", () => {
    const teyvatConfig = { map_key: "teyvat" as const };
    const enkaConfig = { map_key: "enkanomiya" as const };

    expect(isMapConfigForActiveSubmap(null, "enkanomiya")).toBe(false);
    expect(isMapConfigForActiveSubmap(teyvatConfig, "teyvat")).toBe(true);
    // Stale Teyvat config MUST NOT match Enkanomiya
    expect(isMapConfigForActiveSubmap(teyvatConfig, "enkanomiya")).toBe(false);
    expect(isMapConfigForActiveSubmap(enkaConfig, "enkanomiya")).toBe(true);
  });
});
