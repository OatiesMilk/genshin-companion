import { afterEach, describe, expect, it, vi } from "vitest";
import {
  removeMapPinById,
  upsertMapPin,
} from "../hooks/useExplorationMap";
import { api, ApiError } from "../lib/api";
import {
  filterMapPins,
  inferRegionFromWorld,
  latLngToWorld,
  MAP_BOUNDS,
  MAP_SCALE,
  MAX_BOUNDS,
  normalizeAngle,
  WORLD_MAX,
  WORLD_MIN,
  worldToLatLng,
} from "../lib/mapCoords";
import type {
  MapPinResponse,
  PinCategory,
  PlayerPosition,
  TrackerStatusResponse,
  WsEnvelope,
} from "../types/api";

function makePin(overrides: Partial<MapPinResponse> = {}): MapPinResponse {
  return {
    id: 1,
    title: "Test Pin",
    category: "waypoint",
    region: "Mondstadt",
    x: 0,
    y: 0,
    notes: "",
    collected: false,
    is_custom: false,
    route_order: null,
    created_at: "2026-12-08T12:00:00Z",
    updated_at: "2026-12-08T12:00:00Z",
    ...overrides,
  };
}

describe("M3 acceptance: coordinate projection & region invariants", () => {
  it("projects center, all four corners, and cardinal axes symmetrically", () => {
    expect(MAP_SCALE).toBe(1 / 16);
    expect(WORLD_MIN).toBe(-4096);
    expect(WORLD_MAX).toBe(4096);

    // Center
    expect(worldToLatLng(0, 0)).toEqual([0, 0]);
    expect(latLngToWorld(0, 0)).toEqual({ x: 0, y: 0 });

    // Four corners: [lat, lng] = [y / 16, x / 16]
    const corners: Array<{ x: number; y: number; lat: number; lng: number }> = [
      { x: -4096, y: -4096, lat: -256, lng: -256 },
      { x: 4096, y: -4096, lat: -256, lng: 256 },
      { x: -4096, y: 4096, lat: 256, lng: -256 },
      { x: 4096, y: 4096, lat: 256, lng: 256 },
    ];
    for (const c of corners) {
      expect(worldToLatLng(c.x, c.y)).toEqual([c.lat, c.lng]);
      expect(latLngToWorld(c.lat, c.lng)).toEqual({ x: c.x, y: c.y });
    }

    // Cardinal axes (0=North +Y, 90=East +X, 180=South -Y, 270=West -X)
    expect(worldToLatLng(0, 4096)).toEqual([256, 0]);
    expect(worldToLatLng(4096, 0)).toEqual([0, 256]);
    expect(worldToLatLng(0, -4096)).toEqual([-256, 0]);
    expect(worldToLatLng(-4096, 0)).toEqual([0, -256]);

    // MAX_BOUNDS pads MAP_BOUNDS symmetrically by 32 units
    expect(MAX_BOUNDS[0][0]).toBeLessThan(MAP_BOUNDS[0][0]);
    expect(MAX_BOUNDS[0][1]).toBeLessThan(MAP_BOUNDS[0][1]);
    expect(MAX_BOUNDS[1][0]).toBeGreaterThan(MAP_BOUNDS[1][0]);
    expect(MAX_BOUNDS[1][1]).toBeGreaterThan(MAP_BOUNDS[1][1]);
  });

  it("infers all six Teyvat regions and central fallback from world coords", () => {
    expect(inferRegionFromWorld(2044, -26)).toBe("Mondstadt");
    expect(inferRegionFromWorld(1523, -577)).toBe("Liyue");
    expect(inferRegionFromWorld(2818, -2219)).toBe("Inazuma");
    expect(inferRegionFromWorld(224, -1185)).toBe("Sumeru");
    expect(inferRegionFromWorld(318, 385)).toBe("Fontaine");
    expect(inferRegionFromWorld(-1761, -1272)).toBe("Natlan");
    expect(inferRegionFromWorld(-1644, 497)).toBe("Nod-Krai");
    expect(inferRegionFromWorld(-240, 2395)).toBe("Snezhnaya");
    expect(inferRegionFromWorld(3600, 3600)).toBe("Teyvat");
  });
});

describe("M3 acceptance: pin filtering combinations across all categories", () => {
  const categories: PinCategory[] = [
    "waypoint",
    "oculus",
    "chest",
    "specialty",
    "boss",
    "domain",
    "custom",
  ];

  const pins: MapPinResponse[] = categories.map((category, idx) =>
    makePin({
      id: idx + 1,
      title: `Pin ${category}`,
      category,
      region: idx % 2 === 0 ? "Mondstadt" : "Fontaine",
      notes: idx === 6 ? "Route stop alpha" : "",
      collected: idx % 2 === 1,
      is_custom: category === "custom",
      route_order: category === "custom" ? 1 : null,
    })
  );

  it("filters every PinCategory individually and in combination with hideCollected and search", () => {
    for (const category of categories) {
      const onlyCategory = filterMapPins(pins, {
        category,
        hideCollected: false,
      });
      expect(onlyCategory).toHaveLength(1);
      expect(onlyCategory[0].category).toBe(category);
    }

    const uncollectedFontaine = filterMapPins(pins, {
      category: "all",
      hideCollected: true,
      search: "  fontaine ",
    });
    expect(uncollectedFontaine).toEqual([]);

    const customByNotes = filterMapPins(pins, {
      category: "custom",
      hideCollected: true,
      search: "ROUTE STOP",
    });
    expect(customByNotes.map((p) => p.id)).toEqual([7]);
  });

  it("preserves pin array immutability on upsert and delete helpers", () => {
    const original = [pins[0], pins[1]];
    const added = upsertMapPin(original, pins[2]);
    expect(original).toHaveLength(2);
    expect(added.map((p) => p.id)).toEqual([1, 2, 3]);

    const removed = removeMapPinById(added, 2);
    expect(added).toHaveLength(3);
    expect(removed.map((p) => p.id)).toEqual([1, 3]);
  });
});

describe("M3 acceptance: WebSocket envelopes & rotation contract", () => {
  it("parses player_position and tracker_status JSON frames and preserves heading invariants", () => {
    const rawFrames = [
      JSON.stringify({
        type: "notes_update",
        payload: {
          current_resin: 120,
          max_resin: 200,
          resin_recovery_seconds: 38400,
          completed_commissions: 4,
          max_commissions: 4,
          claimed_commission_reward: true,
          realm_currency: 1200,
          max_realm_currency: 2400,
          parametric_transformer_ready: true,
          parametric_transformer_recovery_seconds: 0,
          expeditions: [],
          fetched_at: "2026-12-08T12:00:00Z",
          is_mock: true,
          stale: false,
        },
      }),
      JSON.stringify({
        type: "tracker_status",
        payload: {
          running: true,
          mode: "mock",
          hz: 8,
          confidence_threshold: 0.55,
          monitor_index: 1,
          last_position: null,
          last_error: null,
          started_at: "2026-12-08T12:00:00Z",
        },
      }),
      JSON.stringify({
        type: "player_position",
        payload: {
          x: 920,
          y: 1180,
          angle: 360,
          confidence: 0.91,
          region: "teyvat",
        },
      }),
      JSON.stringify({ type: "pong" }),
    ];

    let trackerStatus: TrackerStatusResponse | null = null;
    let playerPosition: PlayerPosition | null = null;
    let pongCount = 0;

    for (const raw of rawFrames) {
      const envelope = JSON.parse(raw) as WsEnvelope;
      if (envelope.type === "tracker_status") {
        trackerStatus = envelope.payload;
      } else if (envelope.type === "player_position") {
        playerPosition = envelope.payload;
      } else if (envelope.type === "pong") {
        pongCount += 1;
      }
    }

    expect(trackerStatus?.running).toBe(true);
    expect(trackerStatus?.mode).toBe("mock");
    expect(playerPosition).not.toBeNull();
    expect(worldToLatLng(playerPosition!.x, playerPosition!.y)).toEqual([
      1180 / 16,
      920 / 16,
    ]);
    expect(normalizeAngle(playerPosition!.angle)).toBe(0);
    expect(pongCount).toBe(1);
  });
});

describe("M3 acceptance: frontend REST API client contract", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("serializes map pin filters, PATCH route_order: null, DELETE 204, and tracker calls", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith("/api/map/pins?")) {
        return new Response(JSON.stringify([makePin({ id: 5, category: "oculus" })]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "/api/map/pins/5" && init?.method === "PATCH") {
        return new Response(JSON.stringify(makePin({ id: 5, route_order: null })), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "/api/map/pins/5" && init?.method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      if (url === "/api/map/tracker/start" && init?.method === "POST") {
        return new Response(
          JSON.stringify({ detail: "Origin not allowed." }),
          {
            status: 403,
            statusText: "Forbidden",
            headers: { "Content-Type": "application/json" },
          }
        );
      }
      return new Response(
        JSON.stringify({
          running: false,
          mode: "mock",
          hz: 8,
          confidence_threshold: 0.55,
          monitor_index: 1,
          last_position: null,
          last_error: null,
          started_at: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });

    vi.stubGlobal("fetch", fetchMock);

    const pins = await api.getMapPins({
      category: "oculus",
      collected: false,
      region: "Mondstadt",
    });
    expect(pins).toHaveLength(1);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/map/pins?category=oculus&collected=false&region=Mondstadt",
      expect.any(Object)
    );

    const cleared = await api.updateMapPin(5, { route_order: null });
    expect(cleared.route_order).toBeNull();
    const patchCall = fetchMock.mock.calls[1];
    expect(JSON.parse(String(patchCall[1]?.body))).toEqual({ route_order: null });

    await expect(api.deleteMapPin(5)).resolves.toBeUndefined();

    const status = await api.getTrackerStatus();
    expect(status.mode).toBe("mock");

    await expect(api.startTracker({ region: "teyvat" })).rejects.toThrow(ApiError);
  });
});
