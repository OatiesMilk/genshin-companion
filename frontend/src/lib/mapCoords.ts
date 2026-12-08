import type { MapPinResponse, PinCategory } from "../types/api";

export const WORLD_MIN = -4096;
export const WORLD_MAX = 4096;
export const MAP_SCALE = 1 / 16;

export const MAP_BOUNDS: [[number, number], [number, number]] = [
  [WORLD_MIN * MAP_SCALE, WORLD_MIN * MAP_SCALE],
  [WORLD_MAX * MAP_SCALE, WORLD_MAX * MAP_SCALE],
];

export const MAX_BOUNDS: [[number, number], [number, number]] = [
  [-288, -288],
  [288, 288],
];

export const TEYVAT_REGIONS = [
  "Mondstadt",
  "Liyue",
  "Inazuma",
  "Sumeru",
  "Fontaine",
  "Natlan",
] as const;

export function clampWorldCoord(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  const clamped = Math.min(WORLD_MAX, Math.max(WORLD_MIN, value));
  return Object.is(clamped, -0) ? 0 : clamped;
}

function roundToTwo(value: number): number {
  const rounded = Math.round(value * 100) / 100;
  return Object.is(rounded, -0) ? 0 : rounded;
}

export function worldToLatLng(x: number, y: number): [number, number] {
  const safeX = clampWorldCoord(x);
  const safeY = clampWorldCoord(y);
  const lat = safeY * MAP_SCALE;
  const lng = safeX * MAP_SCALE;
  return [Object.is(lat, -0) ? 0 : lat, Object.is(lng, -0) ? 0 : lng];
}

export function latLngToWorld(
  lat: number,
  lng: number
): { x: number; y: number } {
  const safeLat = Number.isFinite(lat) ? lat : 0;
  const safeLng = Number.isFinite(lng) ? lng : 0;
  const x = roundToTwo(clampWorldCoord(safeLng / MAP_SCALE));
  const y = roundToTwo(clampWorldCoord(safeLat / MAP_SCALE));
  return { x, y };
}

export function normalizeAngle(angle: number): number {
  if (!Number.isFinite(angle)) {
    return 0;
  }
  const normalized = ((angle % 360) + 360) % 360;
  return Object.is(normalized, -0) || normalized === 360 ? 0 : normalized;
}

export interface MapPinFilterOptions {
  category: PinCategory | "all";
  hideCollected: boolean;
  search?: string;
}

export function filterMapPins(
  pins: MapPinResponse[],
  options: MapPinFilterOptions
): MapPinResponse[] {
  const query = options.search?.trim().toLowerCase() ?? "";

  return pins.filter((pin) => {
    if (options.category !== "all" && pin.category !== options.category) {
      return false;
    }
    if (options.hideCollected && pin.collected) {
      return false;
    }
    if (query.length > 0) {
      const haystack =
        `${pin.title} ${pin.region} ${pin.category} ${pin.notes}`.toLowerCase();
      if (!haystack.includes(query)) {
        return false;
      }
    }
    return true;
  });
}

export function inferRegionFromWorld(x: number, y: number): string {
  if (x >= 1800 && y <= -800) return "Inazuma";
  if (x >= 150 && y >= 550) return "Mondstadt";
  if (x >= -1300 && x < 1100 && y >= -1200 && y < 700) return "Liyue";
  if (x < -900 && y >= 450 && x >= -2700) return "Fontaine";
  if (x < -800 && y < 450 && x >= -2800) return "Sumeru";
  if (x < -2500) return "Natlan";
  return "Teyvat";
}
