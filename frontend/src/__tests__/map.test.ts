import { describe, expect, it } from "vitest";
import { removeMapPinById, upsertMapPin } from "../hooks/useExplorationMap";
import {
  clampWorldCoord,
  filterMapPins,
  latLngToWorld,
  MAP_BOUNDS,
  MAP_SCALE,
  normalizeAngle,
  WORLD_MAX,
  WORLD_MIN,
  worldToLatLng,
} from "../lib/mapCoords";
import type {
  MapPinResponse,
  PlayerPosition,
  TrackerStatusResponse,
  WsEnvelope,
} from "../types/api";

function makePin(overrides: Partial<MapPinResponse> = {}): MapPinResponse {
  return {
    id: 1,
    title: "Mondstadt Teleport Waypoint",
    category: "waypoint",
    region: "Mondstadt",
    x: 920,
    y: 1180,
    notes: "Main city gate",
    collected: false,
    is_custom: false,
    route_order: null,
    created_at: "2026-12-08T12:00:00Z",
    updated_at: "2026-12-08T12:00:00Z",
    ...overrides,
  };
}

describe("mapCoords coordinate projection & clamping", () => {
  it("uses locked Teyvat CRS.Simple scale and bounds", () => {
    expect(WORLD_MIN).toBe(-4096);
    expect(WORLD_MAX).toBe(4096);
    expect(MAP_SCALE).toBe(1 / 16);
    expect(MAP_BOUNDS).toEqual([
      [-256, -256],
      [256, 256],
    ]);
  });

  it("round-trips worldToLatLng and latLngToWorld accurately", () => {
    const samples: [number, number][] = [
      [0, 0],
      [920, 1180],
      [-1340.5, -1120.25],
      [4096, -4096],
      [-4096, 4096],
    ];

    for (const [x, y] of samples) {
      const [lat, lng] = worldToLatLng(x, y);
      expect(lat).toBe(y * MAP_SCALE);
      expect(lng).toBe(x * MAP_SCALE);

      const roundTrip = latLngToWorld(lat, lng);
      expect(roundTrip.x).toBe(x);
      expect(roundTrip.y).toBe(y);
    }
  });

  it("clamps coordinates outside [-4096, 4096] and handles non-finite inputs", () => {
    expect(clampWorldCoord(5500)).toBe(4096);
    expect(clampWorldCoord(-9999)).toBe(-4096);
    expect(clampWorldCoord(Number.NaN)).toBe(0);
    expect(clampWorldCoord(Number.POSITIVE_INFINITY)).toBe(0);

    expect(worldToLatLng(8192, -8192)).toEqual([-256, 256]);
    expect(latLngToWorld(400, -400)).toEqual({ x: -4096, y: 4096 });
    expect(latLngToWorld(-0, -0)).toEqual({ x: 0, y: 0 });
  });

  it("normalizes heading angles cleanly into [0, 360)", () => {
    expect(normalizeAngle(0)).toBe(0);
    expect(normalizeAngle(-0)).toBe(0);
    expect(normalizeAngle(90)).toBe(90);
    expect(normalizeAngle(360)).toBe(0);
    expect(normalizeAngle(725.5)).toBe(5.5);
    expect(normalizeAngle(-45)).toBe(315);
    expect(normalizeAngle(-360)).toBe(0);
    expect(normalizeAngle(Number.NaN)).toBe(0);
  });

  it("aligns off-center reference-map landmarks 1:1 with MAP_BOUNDS and worldToLatLng", () => {
    // Backend maps world x in [-4096, 4096] linearly across image width, y top-down across height.
    // Leaflet imageOverlay uses MAP_BOUNDS ([-256, -256] to [256, 256]).
    const [[southLat, westLng], [northLat, eastLng]] = MAP_BOUNDS;
    expect(westLng).toBe(-256);
    expect(eastLng).toBe(256);
    expect(southLat).toBe(-256);
    expect(northLat).toBe(256);

    const landmarkX = 2048;
    const landmarkY = -1024;
    const xFrac = (landmarkX - WORLD_MIN) / (WORLD_MAX - WORLD_MIN); // 0.75
    const yFracFromTop = (WORLD_MAX - landmarkY) / (WORLD_MAX - WORLD_MIN); // 0.625

    const overlayLng = westLng + xFrac * (eastLng - westLng); // +128
    const overlayLat = northLat - yFracFromTop * (northLat - southLat); // -64
    const [markerLat, markerLng] = worldToLatLng(landmarkX, landmarkY);

    expect(markerLng).toBe(overlayLng);
    expect(markerLat).toBe(overlayLat);
  });
});

describe("filterMapPins", () => {
  const samplePins: MapPinResponse[] = [
    makePin({
      id: 1,
      title: "Mondstadt Teleport Waypoint",
      category: "waypoint",
      region: "Mondstadt",
      collected: false,
    }),
    makePin({
      id: 2,
      title: "Anemoculus near Starfell Lake",
      category: "oculus",
      region: "Mondstadt",
      notes: "High cliff wind current",
      collected: true,
    }),
    makePin({
      id: 3,
      title: "Liyue Luxurious Chest",
      category: "chest",
      region: "Liyue",
      collected: false,
      is_custom: true,
    }),
    makePin({
      id: 4,
      title: "Silk Flower Cluster",
      category: "specialty",
      region: "Liyue",
      notes: "Yujing Terrace",
      collected: true,
    }),
  ];

  it("filters by category", () => {
    const waypoints = filterMapPins(samplePins, {
      category: "waypoint",
      hideCollected: false,
    });
    expect(waypoints.map((p) => p.id)).toEqual([1]);

    const all = filterMapPins(samplePins, {
      category: "all",
      hideCollected: false,
    });
    expect(all).toHaveLength(4);
  });

  it("hides collected pins when hideCollected is true", () => {
    const uncollected = filterMapPins(samplePins, {
      category: "all",
      hideCollected: true,
    });
    expect(uncollected.map((p) => p.id)).toEqual([1, 3]);
  });

  it("filters by case-insensitive search across title, region, category, and notes", () => {
    expect(
      filterMapPins(samplePins, {
        category: "all",
        hideCollected: false,
        search: "liyue",
      }).map((p) => p.id)
    ).toEqual([3, 4]);

    expect(
      filterMapPins(samplePins, {
        category: "all",
        hideCollected: false,
        search: "yujing",
      }).map((p) => p.id)
    ).toEqual([4]);

    expect(
      filterMapPins(samplePins, {
        category: "oculus",
        hideCollected: true,
        search: "starfell",
      })
    ).toEqual([]);
  });
});

describe("WebSocket player_position & tracker_status handling", () => {
  it("handles player_position and tracker_status envelopes and pin state updates", () => {
    const posEnvelope: WsEnvelope = {
      type: "player_position",
      payload: {
        x: 1234.5,
        y: -567.8,
        angle: 90,
        confidence: 0.92,
        region: "teyvat",
      },
    };

    const statusEnvelope: WsEnvelope = {
      type: "tracker_status",
      payload: {
        running: false,
        mode: "mock",
        hz: 8,
        confidence_threshold: 0.55,
        monitor_index: 1,
        last_position: {
          x: 920,
          y: 1180,
          angle: 45,
          confidence: 0.94,
          region: "teyvat",
        },
        last_error: "Monitor capture interrupted",
        started_at: null,
      },
    };

    const state: {
      currentPosition: PlayerPosition | null;
      currentStatus: TrackerStatusResponse | null;
      mapError: string | null;
    } = {
      currentPosition: null,
      currentStatus: null,
      mapError: null,
    };

    const dispatch = (envelope: WsEnvelope) => {
      if (envelope.type === "player_position") {
        state.currentPosition = envelope.payload;
      } else if (envelope.type === "tracker_status") {
        state.currentStatus = envelope.payload;
        if (envelope.payload.last_position) {
          state.currentPosition = envelope.payload.last_position;
        }
        if (envelope.payload.last_error) {
          state.mapError = envelope.payload.last_error;
        }
      }
    };

    dispatch(posEnvelope);
    expect(state.currentPosition).toEqual({
      x: 1234.5,
      y: -567.8,
      angle: 90,
      confidence: 0.92,
      region: "teyvat",
    });
    expect(state.currentStatus).toBeNull();

    dispatch(statusEnvelope);
    expect(state.currentStatus?.running).toBe(false);
    expect(state.currentStatus?.mode).toBe("mock");
    expect(state.mapError).toBe("Monitor capture interrupted");
    expect(state.currentPosition?.x).toBe(920);
  });

  it("upserts and removes map pins cleanly without duplicates", () => {
    const pin1 = makePin({ id: 10, collected: false });
    const pin2 = makePin({ id: 11, title: "Custom Pin", is_custom: true });

    const added = upsertMapPin(upsertMapPin([], pin1), pin2);
    expect(added.map((p) => p.id)).toEqual([10, 11]);

    const updated = upsertMapPin(added, { ...pin1, collected: true });
    expect(updated).toHaveLength(2);
    expect(updated[0].collected).toBe(true);

    const removed = removeMapPinById(updated, 10);
    expect(removed.map((p) => p.id)).toEqual([11]);
  });
});
