import { buildGoalsByDomainId } from "./plannerMatch";
import type {
  AscensionCalculateRequest,
  CharacterBuildResponse,
  DomainScheduleItem,
  FarmingGoalResponse,
  MaterialOverlayResponse,
  MaterialRequirementItem,
  RosterCharacter,
  TimerResponse,
  WeaponBuildResponse,
} from "../types/api";

export type RosterPickerMode = "owned" | "prefarm";

export const ELEMENT_FILTERS = [
  "All",
  "Pyro",
  "Hydro",
  "Anemo",
  "Electro",
  "Dendro",
  "Cryo",
  "Geo",
] as const;

export type ElementFilter = (typeof ELEMENT_FILTERS)[number];

export const ASCENSION_BOUNDARIES = [20, 40, 50, 60, 70, 80] as const;

export function isAscensionBoundary(level: number): boolean {
  return (ASCENSION_BOUNDARIES as readonly number[]).includes(level);
}

export function formatLevelWithAscension(
  level: number,
  ascended: boolean
): string {
  if (ascended && isAscensionBoundary(level)) {
    return `${level}+`;
  }
  return String(level);
}

export interface BuildDraft {
  character_key: string;
  is_prefarm: boolean;
  current_level: number;
  current_ascended: boolean;
  target_level: number;
  normal_current: number;
  normal_target: number;
  skill_current: number;
  skill_target: number;
  burst_current: number;
  burst_target: number;
}

export function createBuildDraftFromCharacter(
  character: RosterCharacter,
  mode: RosterPickerMode
): BuildDraft {
  if (mode === "owned" && character.owned) {
    const currentLevel = Math.min(90, Math.max(1, character.current_level));
    const targetLevel = Math.max(currentLevel, 90);
    return {
      character_key: character.key,
      is_prefarm: false,
      current_level: currentLevel,
      current_ascended: false,
      target_level: targetLevel,
      normal_current: 1,
      normal_target: 9,
      skill_current: 1,
      skill_target: 9,
      burst_current: 1,
      burst_target: 9,
    };
  }

  return {
    character_key: character.key,
    is_prefarm: true,
    current_level: 1,
    current_ascended: false,
    target_level: 90,
    normal_current: 1,
    normal_target: 9,
    skill_current: 1,
    skill_target: 9,
    burst_current: 1,
    burst_target: 9,
  };
}

export function toCalculateRequest(draft: BuildDraft): AscensionCalculateRequest {
  return {
    character_key: draft.character_key,
    current_level: draft.current_level,
    current_ascended: isAscensionBoundary(draft.current_level)
      ? draft.current_ascended
      : false,
    target_level: draft.target_level,
    normal_current: draft.normal_current,
    normal_target: draft.normal_target,
    skill_current: draft.skill_current,
    skill_target: draft.skill_target,
    burst_current: draft.burst_current,
    burst_target: draft.burst_target,
  };
}

export function filterRosterCharacters(
  characters: RosterCharacter[],
  options: {
    mode: RosterPickerMode;
    search?: string;
    element?: ElementFilter;
  }
): RosterCharacter[] {
  const query = options.search?.trim().toLowerCase() ?? "";
  const element = options.element ?? "All";

  return characters.filter((char) => {
    if (options.mode === "owned" && !char.owned) {
      return false;
    }
    if (element !== "All" && char.element.toLowerCase() !== element.toLowerCase()) {
      return false;
    }
    if (query.length > 0) {
      const haystack =
        `${char.name} ${char.element} ${char.region} ${char.talent_series} ${char.specialty_name}`.toLowerCase();
      if (!haystack.includes(query)) {
        return false;
      }
    }
    return true;
  });
}

export function getRemainingMaterialCount(
  item: Pick<MaterialRequirementItem, "required" | "owned">
): number {
  return Math.max(0, item.required - item.owned);
}

export function getOverlayRemainingSummary(
  overlay: Pick<
    MaterialOverlayResponse,
    "material_name" | "remaining_count" | "total_count" | "collected_count"
  >
): string {
  return `Farming: ${overlay.material_name} (${overlay.remaining_count}/${overlay.total_count} remaining)`;
}

export function getExpiredOverlayNodeIds(
  overlay: MaterialOverlayResponse | null,
  nowMs: number
): string[] {
  if (!overlay) return [];
  const expired: string[] = [];
  for (const node of overlay.nodes) {
    if (!node.collected || !node.respawn_at) continue;
    const respawnMs = Date.parse(node.respawn_at);
    if (!Number.isNaN(respawnMs) && nowMs >= respawnMs) {
      expired.push(node.node_id);
    }
  }
  expired.sort();
  return expired;
}

export function getOverlayExpiryTriggerKey(
  overlay: MaterialOverlayResponse | null,
  nowMs: number
): string | null {
  if (!overlay) return null;
  const expiredIds = getExpiredOverlayNodeIds(overlay, nowMs);
  if (expiredIds.length === 0) return null;
  return `${overlay.material_key}:${expiredIds.join(",")}`;
}

export function getGroupedTimerExpiryTriggerKey(
  timers: TimerResponse[],
  nowMs: number
): string | null {
  const expiredKeys: string[] = [];
  for (const timer of timers) {
    if (!timer.material_key) continue;
    const expiresMs = Date.parse(timer.expires_at);
    if (!Number.isNaN(expiresMs) && nowMs >= expiresMs) {
      expiredKeys.push(
        `${timer.id}:${timer.material_key}:${timer.expires_at}:${timer.harvested_count}`
      );
    }
  }
  if (expiredKeys.length === 0) return null;
  expiredKeys.sort();
  return expiredKeys.join("|");
}

export async function refreshOverlayThenTimers(
  materialKey: string,
  refreshOverlay: (key: string) => Promise<MaterialOverlayResponse | null>,
  fetchTimers: () => Promise<TimerResponse[]>
): Promise<{
  overlay: MaterialOverlayResponse | null;
  timers: TimerResponse[] | null;
}> {
  const overlay = await refreshOverlay(materialKey);
  if (overlay === null) {
    return { overlay: null, timers: null };
  }
  try {
    const timers = await fetchTimers();
    return { overlay, timers };
  } catch {
    return { overlay, timers: null };
  }
}

export function isGroupedMaterialTimer(
  timer: Pick<TimerResponse, "material_key" | "harvested_count">
): boolean {
  return timer.material_key !== null || timer.harvested_count > 1;
}

export function formatGroupedNodeCount(harvestedCount: number): string {
  const safeCount = Math.max(1, Math.floor(harvestedCount));
  return `×${safeCount} nodes`;
}

export function buildPlannerTargetsByDomainId(
  goals: FarmingGoalResponse[],
  builds: CharacterBuildResponse[],
  domains: DomainScheduleItem[],
  weaponBuilds: WeaponBuildResponse[] = []
): Map<string, string[]> {
  const combined = buildGoalsByDomainId(goals, domains);

  for (const dom of domains) {
    const domName = dom.domain_name.trim().toLowerCase();
    const domSeries = dom.series_name.trim().toLowerCase();

    if (dom.category === "talent") {
      for (const build of builds) {
        if (build.completed) continue;
        if (
          build.talent_domain.trim().toLowerCase() === domName &&
          build.talent_series.trim().toLowerCase() === domSeries
        ) {
          const existing = combined.get(dom.id) ?? [];
          if (!existing.includes(build.character_name)) {
            combined.set(dom.id, [...existing, build.character_name]);
          }
        }
      }
    } else if (dom.category === "weapon") {
      for (const build of weaponBuilds) {
        if (build.completed) continue;
        if (
          build.domain_name.trim().toLowerCase() === domName &&
          build.material_series.trim().toLowerCase() === domSeries
        ) {
          const existing = combined.get(dom.id) ?? [];
          if (!existing.includes(build.weapon_name)) {
            combined.set(dom.id, [...existing, build.weapon_name]);
          }
        }
      }
    }
  }

  return combined;
}
