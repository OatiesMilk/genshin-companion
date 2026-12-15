import type {
  CharacterBuildResponse,
  MaterialRequirementItem,
  WeaponBuildResponse,
} from "../types/api";

export const NATURAL_RESIN_PER_DAY = 180;
export const RESIN_REGEN_SECONDS = 480;

export const WL8_RATES = {
  WORLD_BOSS_DROPS_PER_RUN: 2.55,
  WORLD_BOSS_RESIN: 40,
  TALENT_BOOK_T3_EQUIV_PER_RUN: 2.2,
  WEAPON_MAT_T3_EQUIV_PER_RUN: 3.2,
  DOMAIN_RESIN: 20,
  WEEKLY_BOSS_DROPS_PER_RUN: 2.4,
  WEEKLY_BOSS_RESIN: 30,
  HEROS_WIT_EXP_PER_BOOK: 20_000,
  LEYLINE_EXP_PER_RUN: 122_500,
  LEYLINE_MORA_PER_RUN: 60_000,
  LEYLINE_RESIN: 20,
} as const;

export interface ResinSpendingBreakdown {
  effectiveResin: number;
  maxResin: number;
  isCapped: boolean;
  condensed: number;
  domains: number;
  worldBosses: number;
  weeklyBosses: number;
  secondsToNext40: number | null;
  next40Target: number | null;
}

export interface ResinEstimateBreakdown {
  totalResin: number;
  days: number;
  bossResin: number;
  talentDomainResin: number;
  weaponDomainResin: number;
  weeklyBossResin: number;
  moraResin: number;
  expResin: number;
  mysticOreRemaining: number;
}

const ZERO_RESIN_ESTIMATE: ResinEstimateBreakdown = {
  totalResin: 0,
  days: 0,
  bossResin: 0,
  talentDomainResin: 0,
  weaponDomainResin: 0,
  weeklyBossResin: 0,
  moraResin: 0,
  expResin: 0,
  mysticOreRemaining: 0,
};

export function getResinSpendingBreakdown(
  effectiveResin: number,
  maxResin: number,
  secondsToNext: number
): ResinSpendingBreakdown {
  const safeResin = Number.isFinite(effectiveResin)
    ? Math.max(0, Math.floor(effectiveResin))
    : 0;
  const safeMax = Number.isFinite(maxResin) ? Math.max(1, Math.floor(maxResin)) : 200;
  const safeSeconds = Number.isFinite(secondsToNext)
    ? Math.max(0, Math.floor(secondsToNext))
    : 0;

  const isCapped = safeResin >= safeMax;
  const condensed = Math.floor(safeResin / 40);
  const domains = Math.floor(safeResin / 20);
  const worldBosses = Math.floor(safeResin / 40);
  const weeklyBosses = Math.floor(safeResin / 30);

  if (isCapped) {
    return {
      effectiveResin: safeResin,
      maxResin: safeMax,
      isCapped: true,
      condensed,
      domains,
      worldBosses,
      weeklyBosses,
      secondsToNext40: null,
      next40Target: null,
    };
  }

  const rem40 = safeResin % 40;
  const deltaTo40 = rem40 === 0 ? 40 : 40 - rem40;
  const next40Target = Math.min(safeMax, safeResin + deltaTo40);
  const steps = Math.max(1, next40Target - safeResin);
  const baseNext = safeSeconds > 0 ? safeSeconds : RESIN_REGEN_SECONDS;
  const secondsToNext40 = baseNext + (steps - 1) * RESIN_REGEN_SECONDS;

  return {
    effectiveResin: safeResin,
    maxResin: safeMax,
    isCapped: false,
    condensed,
    domains,
    worldBosses,
    weeklyBosses,
    secondsToNext40,
    next40Target,
  };
}

export function estimateMaterialsRemainingResin(
  items: readonly MaterialRequirementItem[],
  ownedOverrides?: Readonly<Record<string, number>>
): ResinEstimateBreakdown {
  let remWorldBoss = 0;
  let remTalentT2 = 0;
  let remTalentT3 = 0;
  let remTalentT4 = 0;
  let remWeaponT2 = 0;
  let remWeaponT3 = 0;
  let remWeaponT4 = 0;
  let remWeaponT5 = 0;
  let remWeeklyBoss = 0;
  let remExpWit = 0;
  let remMora = 0;
  let mysticOreRemaining = 0;

  for (const item of items) {
    const rawOwned =
      ownedOverrides &&
      Object.prototype.hasOwnProperty.call(ownedOverrides, item.key)
        ? ownedOverrides[item.key]
        : item.owned;
    const effectiveOwned = Number.isFinite(rawOwned) ? Math.max(0, rawOwned) : 0;
    const required = Number.isFinite(item.required)
      ? Math.max(0, item.required)
      : 0;
    const rem = Math.max(0, required - effectiveOwned);

    if (rem <= 0) {
      continue;
    }

    switch (item.category) {
      case "world_boss":
        remWorldBoss += rem;
        break;
      case "talent_book_t2":
        remTalentT2 += rem;
        break;
      case "talent_book_t3":
        remTalentT3 += rem;
        break;
      case "talent_book_t4":
        remTalentT4 += rem;
        break;
      case "weapon_domain_t2":
        remWeaponT2 += rem;
        break;
      case "weapon_domain_t3":
        remWeaponT3 += rem;
        break;
      case "weapon_domain_t4":
        remWeaponT4 += rem;
        break;
      case "weapon_domain_t5":
        remWeaponT5 += rem;
        break;
      case "weekly_boss":
        remWeeklyBoss += rem;
        break;
      case "exp_wit":
        remExpWit += rem;
        break;
      case "mora":
        remMora += rem;
        break;
      case "weapon_exp_ore":
        mysticOreRemaining += rem;
        break;
      default:
        // Resin-free categories (local_specialty, crown, gems, mob drops, elite drops)
        break;
    }
  }

  const bossResin =
    remWorldBoss > 0
      ? Math.ceil(remWorldBoss / WL8_RATES.WORLD_BOSS_DROPS_PER_RUN) *
        WL8_RATES.WORLD_BOSS_RESIN
      : 0;

  const talentT3Equiv = remTalentT2 / 3 + remTalentT3 + remTalentT4 * 3;
  const talentDomainResin =
    talentT3Equiv > 0
      ? Math.ceil(talentT3Equiv / WL8_RATES.TALENT_BOOK_T3_EQUIV_PER_RUN) *
        WL8_RATES.DOMAIN_RESIN
      : 0;

  const weaponT3Equiv =
    remWeaponT2 / 3 + remWeaponT3 + remWeaponT4 * 3 + remWeaponT5 * 9;
  const weaponDomainResin =
    weaponT3Equiv > 0
      ? Math.ceil(weaponT3Equiv / WL8_RATES.WEAPON_MAT_T3_EQUIV_PER_RUN) *
        WL8_RATES.DOMAIN_RESIN
      : 0;

  const weeklyBossResin =
    remWeeklyBoss > 0
      ? Math.ceil(remWeeklyBoss / WL8_RATES.WEEKLY_BOSS_DROPS_PER_RUN) *
        WL8_RATES.WEEKLY_BOSS_RESIN
      : 0;

  const expResin =
    remExpWit > 0
      ? Math.ceil(
          (remExpWit * WL8_RATES.HEROS_WIT_EXP_PER_BOOK) /
            WL8_RATES.LEYLINE_EXP_PER_RUN
        ) * WL8_RATES.LEYLINE_RESIN
      : 0;

  const moraResin =
    remMora > 0
      ? Math.ceil(remMora / WL8_RATES.LEYLINE_MORA_PER_RUN) *
        WL8_RATES.LEYLINE_RESIN
      : 0;

  const totalResin =
    bossResin +
    talentDomainResin +
    weaponDomainResin +
    weeklyBossResin +
    moraResin +
    expResin;

  const days = totalResin <= 0 ? 0 : totalResin / NATURAL_RESIN_PER_DAY;

  return {
    totalResin,
    days,
    bossResin,
    talentDomainResin,
    weaponDomainResin,
    weeklyBossResin,
    moraResin,
    expResin,
    mysticOreRemaining,
  };
}

export function estimateCharacterBuildResin(
  build: Pick<
    CharacterBuildResponse,
    "completed" | "core_materials" | "extra_materials"
  >,
  ownedOverrides?: Readonly<Record<string, number>>
): ResinEstimateBreakdown {
  if (build.completed) {
    return { ...ZERO_RESIN_ESTIMATE };
  }
  return estimateMaterialsRemainingResin(
    [...build.core_materials, ...build.extra_materials],
    ownedOverrides
  );
}

export function estimateWeaponBuildResin(
  build: Pick<
    WeaponBuildResponse,
    "completed" | "core_materials" | "extra_materials"
  >,
  ownedOverrides?: Readonly<Record<string, number>>
): ResinEstimateBreakdown {
  if (build.completed) {
    return { ...ZERO_RESIN_ESTIMATE };
  }
  return estimateMaterialsRemainingResin(
    [...build.core_materials, ...build.extra_materials],
    ownedOverrides
  );
}

export function formatResinEta(totalResin: number): string {
  if (!Number.isFinite(totalResin) || totalResin <= 0) {
    return "0 Resin";
  }
  const rounded = Math.round(totalResin);
  return `~${rounded.toLocaleString()} Resin · ~${(
    rounded / NATURAL_RESIN_PER_DAY
  ).toFixed(1)}d`;
}

export function formatMinutesToHM(totalSeconds: number): string {
  const safeSeconds = Number.isFinite(totalSeconds)
    ? Math.max(0, Math.floor(totalSeconds))
    : 0;
  const totalMinutes = Math.floor(safeSeconds / 60);
  if (totalMinutes < 60) {
    return `${totalMinutes}m`;
  }
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  return `${hours}h ${String(mins).padStart(2, "0")}m`;
}
