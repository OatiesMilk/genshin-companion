import type {
  MapPinResponse,
  PlayerPosition,
  SubMapKey,
  UndergroundFloorOverlay,
} from "../types/api";

export type FloorViewOverride = "surface" | "underground" | null;
export type EffectiveFloorMode = "surface" | "underground";

export interface SubmapDisplayMeta {
  mapKey: SubMapKey;
  mapId: number;
  name: string;
  shortLabel: string;
  defaultMaxNativeZoom: number;
}

export const SUBMAP_ORDER: SubMapKey[] = [
  "teyvat",
  "enkanomiya",
  "chasm_underground",
  "sea_of_bygone_eras",
  "ancient_sacred_mountain",
];

const SUBMAP_META_MAP: Record<SubMapKey, SubmapDisplayMeta> = {
  teyvat: {
    mapKey: "teyvat",
    mapId: 2,
    name: "Teyvat",
    shortLabel: "Teyvat",
    defaultMaxNativeZoom: 6,
  },
  enkanomiya: {
    mapKey: "enkanomiya",
    mapId: 7,
    name: "Enkanomiya",
    shortLabel: "Enkanomiya",
    defaultMaxNativeZoom: 3,
  },
  chasm_underground: {
    mapKey: "chasm_underground",
    mapId: 9,
    name: "The Chasm: Underground Mines",
    shortLabel: "Chasm Mines",
    defaultMaxNativeZoom: 3,
  },
  sea_of_bygone_eras: {
    mapKey: "sea_of_bygone_eras",
    mapId: 34,
    name: "Sea of Bygone Eras",
    shortLabel: "Bygone Eras",
    defaultMaxNativeZoom: 3,
  },
  ancient_sacred_mountain: {
    mapKey: "ancient_sacred_mountain",
    mapId: 36,
    name: "Ancient Sacred Mountain",
    shortLabel: "Sacred Mtn",
    defaultMaxNativeZoom: 3,
  },
};

export function isSubMapKey(
  value: string | null | undefined
): value is SubMapKey {
  if (!value) return false;
  return Object.prototype.hasOwnProperty.call(SUBMAP_META_MAP, value);
}

export function getSubmapDisplayMeta(
  mapKey: SubMapKey | string
): SubmapDisplayMeta {
  if (isSubMapKey(mapKey)) {
    return SUBMAP_META_MAP[mapKey];
  }
  return SUBMAP_META_MAP.teyvat;
}

export function resolveEffectiveFloorMode(
  manualOverride: FloorViewOverride,
  detectedUnderground: boolean
): EffectiveFloorMode {
  if (manualOverride === "surface" || manualOverride === "underground") {
    return manualOverride;
  }
  return detectedUnderground ? "underground" : "surface";
}

export function boundsIntersect(
  a: [number, number, number, number],
  b: [number, number, number, number]
): boolean {
  const [ax0, ay0, ax1, ay1] = a;
  const [bx0, by0, bx1, by1] = b;
  const aMinX = Math.min(ax0, ax1);
  const aMaxX = Math.max(ax0, ax1);
  const aMinY = Math.min(ay0, ay1);
  const aMaxY = Math.max(ay0, ay1);
  const bMinX = Math.min(bx0, bx1);
  const bMaxX = Math.max(bx0, bx1);
  const bMinY = Math.min(by0, by1);
  const bMaxY = Math.max(by0, by1);

  return aMinX <= bMaxX && aMaxX >= bMinX && aMinY <= bMaxY && aMaxY >= bMinY;
}

function floorDistanceToViewportCenter(
  floor: UndergroundFloorOverlay,
  viewport: [number, number, number, number]
): number {
  const [fMinX, fMinY, fMaxX, fMaxY] = floor.world_bounds;
  const [vMinX, vMinY, vMaxX, vMaxY] = viewport;
  const fCx = (fMinX + fMaxX) / 2;
  const fCy = (fMinY + fMaxY) / 2;
  const vCx = (vMinX + vMaxX) / 2;
  const vCy = (vMinY + vMaxY) / 2;
  return Math.hypot(fCx - vCx, fCy - vCy);
}

export function findVisibleUndergroundFloors(
  floors: UndergroundFloorOverlay[],
  viewportWorldBounds: [number, number, number, number] | null,
  activeFloorId: number | null,
  selectedFloorId: number | null,
  maxOverlays = 25
): UndergroundFloorOverlay[] {
  const cap = Math.max(0, Math.floor(maxOverlays));
  if (cap === 0) return [];

  const cachedFloors = floors.filter((floor) => floor.has_local_image);
  if (cachedFloors.length === 0) return [];

  if (selectedFloorId !== null) {
    const pinned = cachedFloors.find(
      (floor) => floor.floor_id === selectedFloorId
    );
    if (pinned) {
      return [pinned];
    }
  }

  if (activeFloorId !== null) {
    const active = cachedFloors.find(
      (floor) => floor.floor_id === activeFloorId
    );
    if (active) {
      return [active];
    }
  }

  if (viewportWorldBounds === null) {
    return cachedFloors.slice(0, cap);
  }

  return cachedFloors
    .filter((floor) => boundsIntersect(floor.world_bounds, viewportWorldBounds))
    .sort((a, b) => {
      const distDiff =
        floorDistanceToViewportCenter(a, viewportWorldBounds) -
        floorDistanceToViewportCenter(b, viewportWorldBounds);
      if (Math.abs(distDiff) > 1e-6) {
        return distDiff;
      }
      return a.floor_id - b.floor_id;
    })
    .slice(0, cap);
}

export function findNearbyUndergroundFloors(
  floors: UndergroundFloorOverlay[],
  viewportWorldBounds: [number, number, number, number] | null,
  limit = 30
): UndergroundFloorOverlay[] {
  const cap = Math.max(0, Math.floor(limit));
  if (cap === 0) return [];

  const cachedFloors = floors.filter((floor) => floor.has_local_image);
  if (cachedFloors.length === 0) return [];

  if (viewportWorldBounds === null) {
    return cachedFloors.slice(0, cap);
  }

  const intersecting = cachedFloors
    .filter((floor) => boundsIntersect(floor.world_bounds, viewportWorldBounds))
    .sort((a, b) => {
      const distDiff =
        floorDistanceToViewportCenter(a, viewportWorldBounds) -
        floorDistanceToViewportCenter(b, viewportWorldBounds);
      if (Math.abs(distDiff) > 1e-6) {
        return distDiff;
      }
      return a.floor_id - b.floor_id;
    });

  if (intersecting.length > 0) {
    return intersecting.slice(0, cap);
  }

  return cachedFloors
    .slice()
    .sort((a, b) => {
      const distDiff =
        floorDistanceToViewportCenter(a, viewportWorldBounds) -
        floorDistanceToViewportCenter(b, viewportWorldBounds);
      if (Math.abs(distDiff) > 1e-6) {
        return distDiff;
      }
      return a.floor_id - b.floor_id;
    })
    .slice(0, cap);
}

export function filterPinsForSubmap(
  pins: MapPinResponse[],
  activeMapKey: SubMapKey
): MapPinResponse[] {
  return activeMapKey === "teyvat" ? pins : [];
}

export function shouldShowPlayerOnSubmap(
  playerPosition: PlayerPosition | null,
  activeMapKey: SubMapKey
): boolean {
  return playerPosition !== null && playerPosition.region === activeMapKey;
}

export function isMapConfigForActiveSubmap<T extends { map_key?: SubMapKey }>(
  mapConfig: T | null | undefined,
  activeMapKey: SubMapKey
): mapConfig is T {
  if (!mapConfig) return false;
  return (mapConfig.map_key ?? "teyvat") === activeMapKey;
}
