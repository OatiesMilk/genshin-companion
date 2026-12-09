import { isAscensionBoundary } from "./m4Helpers";
import type {
  RosterWeapon,
  WeaponBuildCreate,
  WeaponCalculateRequest,
  WeaponType,
} from "../types/api";

export type WeaponPickerMode = "owned" | "prefarm";

export const WEAPON_TYPE_FILTERS = [
  "All",
  "Sword",
  "Claymore",
  "Polearm",
  "Catalyst",
  "Bow",
] as const;

export type WeaponTypeFilter = (typeof WEAPON_TYPE_FILTERS)[number];

export const WEAPON_RARITY_FILTERS = ["All", 5, 4] as const;

export type WeaponRarityFilter = (typeof WEAPON_RARITY_FILTERS)[number];

export interface WeaponBuildDraft {
  weapon_key: string;
  is_prefarm: boolean;
  equipped_by: string | null;
  refinement: number;
  current_level: number;
  current_ascended: boolean;
  target_level: number;
  target_ascended: boolean;
}

export function getWeaponInstanceId(
  weapon: Pick<RosterWeapon, "key" | "equipped_by">
): string {
  return `${weapon.key}:${weapon.equipped_by ?? "catalog"}`;
}

export function createWeaponBuildDraft(
  weapon: Pick<
    RosterWeapon,
    "key" | "owned" | "current_level" | "refinement" | "equipped_by"
  >,
  mode: WeaponPickerMode
): WeaponBuildDraft {
  if (mode === "owned" && weapon.owned) {
    const currentLevel = Math.min(90, Math.max(1, Math.floor(weapon.current_level)));
    const targetLevel = Math.max(currentLevel, 90);
    const refinement = Math.min(5, Math.max(1, Math.floor(weapon.refinement)));
    return {
      weapon_key: weapon.key,
      is_prefarm: false,
      equipped_by: weapon.equipped_by ?? null,
      refinement,
      current_level: currentLevel,
      current_ascended: false,
      target_level: targetLevel,
      target_ascended: false,
    };
  }

  return {
    weapon_key: weapon.key,
    is_prefarm: true,
    equipped_by: null,
    refinement: 1,
    current_level: 1,
    current_ascended: false,
    target_level: 90,
    target_ascended: false,
  };
}

export function normalizeWeaponBuildDraft(
  draft: WeaponBuildDraft,
  preference: "prefer_current" | "prefer_target" = "prefer_current"
): WeaponBuildDraft {
  const currentLevel = Math.min(90, Math.max(1, Math.floor(draft.current_level)));
  const targetLevel = Math.min(
    90,
    Math.max(currentLevel, Math.floor(draft.target_level))
  );

  let currentAscended = isAscensionBoundary(currentLevel)
    ? Boolean(draft.current_ascended)
    : false;
  let targetAscended = isAscensionBoundary(targetLevel)
    ? Boolean(draft.target_ascended)
    : false;

  if (currentLevel === targetLevel && currentAscended && !targetAscended) {
    if (preference === "prefer_target") {
      currentAscended = false;
    } else {
      targetAscended = true;
    }
  }

  return {
    ...draft,
    refinement: Math.min(5, Math.max(1, Math.floor(draft.refinement))),
    current_level: currentLevel,
    current_ascended: currentAscended,
    target_level: targetLevel,
    target_ascended: targetAscended,
  };
}

export function setWeaponDraftCurrentLevel(
  draft: WeaponBuildDraft,
  nextCurrentLevel: number
): WeaponBuildDraft {
  return normalizeWeaponBuildDraft(
    {
      ...draft,
      current_level: nextCurrentLevel,
      current_ascended: isAscensionBoundary(nextCurrentLevel)
        ? draft.current_ascended
        : false,
      target_level: Math.max(draft.target_level, nextCurrentLevel),
    },
    "prefer_current"
  );
}

export function setWeaponDraftTargetLevel(
  draft: WeaponBuildDraft,
  nextTargetLevel: number
): WeaponBuildDraft {
  const clampedTarget = Math.max(draft.current_level, nextTargetLevel);
  return normalizeWeaponBuildDraft(
    {
      ...draft,
      target_level: clampedTarget,
      target_ascended: isAscensionBoundary(clampedTarget)
        ? draft.target_ascended
        : false,
    },
    "prefer_current"
  );
}

export function toggleWeaponDraftCurrentAscended(
  draft: WeaponBuildDraft,
  nextAscended?: boolean
): WeaponBuildDraft {
  const desired =
    typeof nextAscended === "boolean" ? nextAscended : !draft.current_ascended;
  return normalizeWeaponBuildDraft(
    {
      ...draft,
      current_ascended: desired,
    },
    "prefer_current"
  );
}

export function toggleWeaponDraftTargetAscended(
  draft: WeaponBuildDraft,
  nextAscended?: boolean
): WeaponBuildDraft {
  const desired =
    typeof nextAscended === "boolean" ? nextAscended : !draft.target_ascended;
  return normalizeWeaponBuildDraft(
    {
      ...draft,
      target_ascended: desired,
    },
    "prefer_target"
  );
}

export function toWeaponCalculateRequest(
  draft: WeaponBuildDraft
): WeaponCalculateRequest {
  const normalized = normalizeWeaponBuildDraft(draft);
  return {
    weapon_key: normalized.weapon_key,
    current_level: normalized.current_level,
    current_ascended: normalized.current_ascended,
    target_level: normalized.target_level,
    target_ascended: normalized.target_ascended,
  };
}

export function toWeaponBuildCreateRequest(
  draft: WeaponBuildDraft
): WeaponBuildCreate {
  const normalized = normalizeWeaponBuildDraft(draft);
  return {
    weapon_key: normalized.weapon_key,
    is_prefarm: normalized.is_prefarm,
    equipped_by: normalized.is_prefarm ? null : normalized.equipped_by,
    refinement: normalized.refinement,
    current_level: normalized.current_level,
    current_ascended: normalized.current_ascended,
    target_level: normalized.target_level,
    target_ascended: normalized.target_ascended,
  };
}

export function filterRosterWeapons(
  weapons: RosterWeapon[],
  options: {
    mode: WeaponPickerMode;
    search?: string;
    weaponType?: WeaponTypeFilter | WeaponType;
    rarity?: WeaponRarityFilter;
  }
): RosterWeapon[] {
  const query = options.search?.trim().toLowerCase() ?? "";
  const weaponType = options.weaponType ?? "All";
  const rarity = options.rarity ?? "All";

  const seenKeys = new Set<string>();
  const results: RosterWeapon[] = [];

  for (const weapon of weapons) {
    if (options.mode === "owned" && !weapon.owned) {
      continue;
    }

    if (options.mode === "prefarm") {
      if (seenKeys.has(weapon.key)) {
        continue;
      }
      seenKeys.add(weapon.key);
    }

    if (
      weaponType !== "All" &&
      weapon.weapon_type.toLowerCase() !== weaponType.toLowerCase()
    ) {
      continue;
    }

    if (rarity !== "All" && weapon.rarity !== rarity) {
      continue;
    }

    if (query.length > 0) {
      const haystack = `${weapon.name} ${weapon.equipped_by ?? ""} ${weapon.material_series} ${weapon.domain_name} ${weapon.weapon_type}`.toLowerCase();
      if (!haystack.includes(query)) {
        continue;
      }
    }

    results.push(weapon);
  }

  return results;
}

export function getWeaponMaterialStepSize(
  item: { category: string; required: number }
): number {
  if (item.category === "mora" && item.required >= 100_000) {
    return 10_000;
  }
  if (item.category === "weapon_exp_ore" && item.required >= 100) {
    return 10;
  }
  return 1;
}

export type BuildHubFilter = "all" | "characters" | "weapons" | "custom";

export type BuildKind = "char" | "weapon";

export function getScopedBuildKey(kind: BuildKind, buildId: number): string {
  return `${kind}:${buildId}`;
}

export function getScopedMaterialKey(
  kind: BuildKind,
  buildId: number,
  materialKey: string
): string {
  return `${kind}:${buildId}:${materialKey}`;
}

export function resolveFilterOnOpenForm(
  currentFilter: BuildHubFilter,
  targetSection: "characters" | "weapons" | "custom"
): BuildHubFilter {
  if (currentFilter === "all" || currentFilter === targetSection) {
    return currentFilter;
  }
  return targetSection;
}

