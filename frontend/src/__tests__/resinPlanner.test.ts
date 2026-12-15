import { describe, expect, it } from "vitest";
import {
  estimateCharacterBuildResin,
  estimateMaterialsRemainingResin,
  estimateWeaponBuildResin,
  formatMinutesToHM,
  formatResinEta,
  getResinSpendingBreakdown,
  NATURAL_RESIN_PER_DAY,
  RESIN_REGEN_SECONDS,
  WL8_RATES,
} from "../lib/resinPlanner";
import type {
  CharacterBuildResponse,
  MaterialCategory,
  MaterialRequirementItem,
  WeaponBuildResponse,
} from "../types/api";

function makeMaterial(
  category: MaterialCategory,
  required: number,
  owned = 0,
  overrides: Partial<MaterialRequirementItem> = {}
): MaterialRequirementItem {
  return {
    key: `${category}_item`,
    name: `${category} item`,
    category,
    tier: "core",
    required,
    owned,
    map_material_key: null,
    ...overrides,
  };
}

function makeCharacterBuild(
  overrides: Partial<CharacterBuildResponse> = {}
): CharacterBuildResponse {
  return {
    id: 1,
    character_key: "furina",
    character_name: "Furina",
    element: "Hydro",
    rarity: 5,
    region: "Fontaine",
    is_prefarm: false,
    current_level: 1,
    current_ascended: false,
    target_level: 90,
    normal_current: 1,
    normal_target: 9,
    skill_current: 1,
    skill_target: 9,
    burst_current: 1,
    burst_target: 9,
    talent_series: "Justice",
    talent_domain: "Pale Forgotten Glory",
    open_days: ["Tuesday", "Friday", "Sunday"],
    open_today: true,
    core_materials: [],
    extra_materials: [],
    estimated_resin: 0,
    completed: false,
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
    ...overrides,
  };
}

function makeWeaponBuild(
  overrides: Partial<WeaponBuildResponse> = {}
): WeaponBuildResponse {
  return {
    id: 1,
    weapon_key: "splendor_of_tranquil_waters",
    weapon_name: "Splendor of Tranquil Waters",
    weapon_type: "Sword",
    rarity: 5,
    is_prefarm: false,
    equipped_by: "Furina",
    refinement: 1,
    current_level: 1,
    current_ascended: false,
    target_level: 90,
    target_ascended: false,
    material_series: "Pure Sacred Dewdrop",
    domain_name: "Echoes of the Deep Tides",
    domain_region: "Fontaine",
    open_days: ["Tuesday", "Friday", "Sunday"],
    open_today: true,
    core_materials: [],
    extra_materials: [],
    estimated_resin: 0,
    total_mora: 0,
    total_exp: 0,
    completed: false,
    created_at: "2026-12-11T00:00:00Z",
    updated_at: "2026-12-11T00:00:00Z",
    ...overrides,
  };
}

describe("resinPlanner constants", () => {
  it("exposes expected daily regen and WL8 drop rate constants", () => {
    expect(NATURAL_RESIN_PER_DAY).toBe(180);
    expect(RESIN_REGEN_SECONDS).toBe(480);
    expect(WL8_RATES).toEqual({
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
    });
  });
});

describe("estimateMaterialsRemainingResin", () => {
  it("calculates World Boss resin at 2.55 drops per 40 Resin with ceiling rounding", () => {
    expect(
      estimateMaterialsRemainingResin([makeMaterial("world_boss", 1)]).bossResin
    ).toBe(40);
    expect(
      estimateMaterialsRemainingResin([makeMaterial("world_boss", 2)]).bossResin
    ).toBe(40);
    expect(
      estimateMaterialsRemainingResin([makeMaterial("world_boss", 3)]).bossResin
    ).toBe(80);
    expect(
      estimateMaterialsRemainingResin([makeMaterial("world_boss", 5)]).bossResin
    ).toBe(80);
    expect(
      estimateMaterialsRemainingResin([makeMaterial("world_boss", 6)]).bossResin
    ).toBe(120);

    // Full 1->90 character boss requirement (46 drops): ceil(46 / 2.55) * 40 = 19 * 40 = 760
    const fullBoss = estimateMaterialsRemainingResin([
      makeMaterial("world_boss", 46, 0),
    ]);
    expect(fullBoss.bossResin).toBe(760);
    expect(fullBoss.totalResin).toBe(760);
  });

  it("calculates Talent book resin using 3:1 crafting ratio and 2.2 T3-equiv per 20 Resin", () => {
    // 3 T2 = 1 T3-equiv -> ceil(1 / 2.2) * 20 = 20
    expect(
      estimateMaterialsRemainingResin([makeMaterial("talent_book_t2", 3)])
        .talentDomainResin
    ).toBe(20);

    // 9 T2 (3 T3-eq) + 21 T3 (21 T3-eq) + 38 T4 (114 T3-eq) = 138 T3-equiv
    // ceil(138 / 2.2) = 63 runs -> 63 * 20 = 1,260 Resin
    const combined = estimateMaterialsRemainingResin([
      makeMaterial("talent_book_t2", 9, 0),
      makeMaterial("talent_book_t3", 21, 0),
      makeMaterial("talent_book_t4", 38, 0),
    ]);
    expect(combined.talentDomainResin).toBe(1260);
    expect(combined.totalResin).toBe(1260);
    expect(combined.days).toBeCloseTo(7, 5);
  });

  it("calculates Weapon domain material resin using 3:1 crafting ratio and 3.2 T3-equiv per 20 Resin", () => {
    // Remaining: 3 T2 (1) + 14 T3 (14) + 14 T4 (42) + 6 T5 (54) = 111 T3-equiv
    // ceil(111 / 3.2) = ceil(34.6875) = 35 runs -> 35 * 20 = 700 Resin
    const weaponMats = estimateMaterialsRemainingResin([
      makeMaterial("weapon_domain_t2", 5, 2),
      makeMaterial("weapon_domain_t3", 14, 0),
      makeMaterial("weapon_domain_t4", 14, 0),
      makeMaterial("weapon_domain_t5", 6, 0),
    ]);
    expect(weaponMats.weaponDomainResin).toBe(700);
    expect(weaponMats.totalResin).toBe(700);
  });

  it("calculates Weekly Boss resin at 2.4 drops per 30 Resin", () => {
    expect(
      estimateMaterialsRemainingResin([makeMaterial("weekly_boss", 2)])
        .weeklyBossResin
    ).toBe(30);
    expect(
      estimateMaterialsRemainingResin([makeMaterial("weekly_boss", 3)])
        .weeklyBossResin
    ).toBe(60);
    // 18 drops: ceil(18 / 2.4) = 8 runs -> 240 Resin
    const fullWeekly = estimateMaterialsRemainingResin([
      makeMaterial("weekly_boss", 18, 0),
    ]);
    expect(fullWeekly.weeklyBossResin).toBe(240);
    expect(fullWeekly.totalResin).toBe(240);
  });

  it("calculates Mora (60k / 20 Resin) and Hero's Wit (122.5k EXP / 20 Resin at 20k/book)", () => {
    expect(
      estimateMaterialsRemainingResin([makeMaterial("mora", 60_000)]).moraResin
    ).toBe(20);
    expect(
      estimateMaterialsRemainingResin([makeMaterial("mora", 60_001)]).moraResin
    ).toBe(40);
    expect(
      estimateMaterialsRemainingResin([
        makeMaterial("mora", 1_131_445, 50_000),
      ]).moraResin
    ).toBe(380); // ceil(1,081,445 / 60,000) * 20 = 19 * 20 = 380

    // 6 Hero's Wit = 120,000 EXP <= 122,500 -> 20 Resin
    expect(
      estimateMaterialsRemainingResin([makeMaterial("exp_wit", 6)]).expResin
    ).toBe(20);
    // 7 Hero's Wit = 140,000 EXP > 122,500 -> 40 Resin
    expect(
      estimateMaterialsRemainingResin([makeMaterial("exp_wit", 7)]).expResin
    ).toBe(40);
    // 419 Hero's Wit = 8,380,000 EXP -> ceil(8,380,000 / 122,500) * 20 = 69 * 20 = 1,380
    expect(
      estimateMaterialsRemainingResin([makeMaterial("exp_wit", 419)]).expResin
    ).toBe(1380);
  });

  it("excludes Mystic Enhancement Ore (weapon_exp_ore) from Resin while reporting mysticOreRemaining", () => {
    const res = estimateMaterialsRemainingResin([
      makeMaterial("weapon_exp_ore", 907, 100, { tier: "extra" }),
    ]);
    expect(res.totalResin).toBe(0);
    expect(res.days).toBe(0);
    expect(res.mysticOreRemaining).toBe(807);
  });

  it("assigns 0 Resin to all resin-free categories", () => {
    const resinFree: MaterialCategory[] = [
      "local_specialty",
      "crown",
      "gem_sliver",
      "gem_fragment",
      "gem_chunk",
      "gem_gemstone",
      "mob_t1",
      "mob_t2",
      "mob_t3",
      "elite_t2",
      "elite_t3",
      "elite_t4",
    ];

    const res = estimateMaterialsRemainingResin(
      resinFree.map((category) => makeMaterial(category, 99, 0))
    );
    expect(res).toEqual({
      totalResin: 0,
      days: 0,
      bossResin: 0,
      talentDomainResin: 0,
      weaponDomainResin: 0,
      weeklyBossResin: 0,
      moraResin: 0,
      expResin: 0,
      mysticOreRemaining: 0,
    });
  });

  it("returns 0 Resin when all materials are satisfied and clamps negative/overflow owned counts", () => {
    const allMet = estimateMaterialsRemainingResin([
      makeMaterial("world_boss", 46, 60),
      makeMaterial("talent_book_t4", 10, 10),
      makeMaterial("mora", 100_000, 250_000),
      makeMaterial("weapon_exp_ore", 500, 600),
    ]);
    expect(allMet).toEqual({
      totalResin: 0,
      days: 0,
      bossResin: 0,
      talentDomainResin: 0,
      weaponDomainResin: 0,
      weeklyBossResin: 0,
      moraResin: 0,
      expResin: 0,
      mysticOreRemaining: 0,
    });

    // Overflow in one tier (T2) must not subtract from remaining T4 requirement
    const tierClamped = estimateMaterialsRemainingResin([
      makeMaterial("talent_book_t2", 3, 99),
      makeMaterial("talent_book_t4", 1, 0),
    ]);
    // T2 remaining = 0; T4 remaining = 1 -> 3 T3-equiv -> ceil(3 / 2.2) * 20 = 40
    expect(tierClamped.talentDomainResin).toBe(40);

    // Overflow in one category must not reduce another category's resin
    const categoryClamped = estimateMaterialsRemainingResin([
      makeMaterial("mora", 10_000, 5_000_000),
      makeMaterial("world_boss", 2, 0),
    ]);
    expect(categoryClamped.moraResin).toBe(0);
    expect(categoryClamped.bossResin).toBe(40);
    expect(categoryClamped.totalResin).toBe(40);

    // Negative owned clamps to 0
    const negativeOwned = estimateMaterialsRemainingResin([
      makeMaterial("world_boss", 2, -10),
      makeMaterial("weapon_exp_ore", 50, -25),
    ]);
    expect(negativeOwned.bossResin).toBe(40);
    expect(negativeOwned.mysticOreRemaining).toBe(50);
  });

  it("applies ownedOverrides live slider values over stored owned counts", () => {
    const items = [
      makeMaterial("world_boss", 5, 0, { key: "water_that_failed_to_transcend" }),
      makeMaterial("mora", 120_000, 0, { key: "mora", tier: "extra" }),
      makeMaterial("weapon_exp_ore", 200, 50, {
        key: "mystic_enhancement_ore",
        tier: "extra",
      }),
    ];

    const initial = estimateMaterialsRemainingResin(items);
    expect(initial.bossResin).toBe(80);
    expect(initial.moraResin).toBe(40);
    expect(initial.totalResin).toBe(120);
    expect(initial.mysticOreRemaining).toBe(150);

    const overridden = estimateMaterialsRemainingResin(items, {
      water_that_failed_to_transcend: 5,
      mora: 60_000,
      mystic_enhancement_ore: 180,
    });
    expect(overridden.bossResin).toBe(0);
    expect(overridden.moraResin).toBe(20);
    expect(overridden.totalResin).toBe(20);
    expect(overridden.mysticOreRemaining).toBe(20);

    // Negative override also clamps to 0
    const negativeOverride = estimateMaterialsRemainingResin(items, {
      water_that_failed_to_transcend: -3,
    });
    expect(negativeOverride.bossResin).toBe(80);
  });
});

describe("estimateCharacterBuildResin & estimateWeaponBuildResin", () => {
  it("returns all zeros for completed character and weapon builds", () => {
    const completedChar = makeCharacterBuild({
      completed: true,
      core_materials: [makeMaterial("world_boss", 46, 0)],
      extra_materials: [makeMaterial("mora", 1_000_000, 0, { tier: "extra" })],
    });
    expect(estimateCharacterBuildResin(completedChar)).toEqual({
      totalResin: 0,
      days: 0,
      bossResin: 0,
      talentDomainResin: 0,
      weaponDomainResin: 0,
      weeklyBossResin: 0,
      moraResin: 0,
      expResin: 0,
      mysticOreRemaining: 0,
    });

    const completedWeapon = makeWeaponBuild({
      completed: true,
      core_materials: [makeMaterial("weapon_domain_t5", 6, 0)],
      extra_materials: [
        makeMaterial("weapon_exp_ore", 907, 0, { tier: "extra" }),
        makeMaterial("mora", 1_000_000, 0, { tier: "extra" }),
      ],
    });
    expect(estimateWeaponBuildResin(completedWeapon)).toEqual({
      totalResin: 0,
      days: 0,
      bossResin: 0,
      talentDomainResin: 0,
      weaponDomainResin: 0,
      weeklyBossResin: 0,
      moraResin: 0,
      expResin: 0,
      mysticOreRemaining: 0,
    });
  });

  it("combines core and extra materials and applies ownedOverrides on active builds", () => {
    const charBuild = makeCharacterBuild({
      completed: false,
      core_materials: [
        makeMaterial("world_boss", 5, 0, { key: "boss_drop" }),
        makeMaterial("talent_book_t3", 4, 0, { key: "guide_justice" }),
      ],
      extra_materials: [
        makeMaterial("weekly_boss", 2, 0, { key: "weekly_drop", tier: "extra" }),
        makeMaterial("exp_wit", 6, 0, { key: "heros_wit", tier: "extra" }),
        makeMaterial("mora", 60_000, 0, { key: "mora", tier: "extra" }),
      ],
    });

    const charEst = estimateCharacterBuildResin(charBuild);
    // boss: 80, talent: ceil(4/2.2)*20 = 40, weekly: 30, exp: 20, mora: 20 -> total 190
    expect(charEst.bossResin).toBe(80);
    expect(charEst.talentDomainResin).toBe(40);
    expect(charEst.weeklyBossResin).toBe(30);
    expect(charEst.expResin).toBe(20);
    expect(charEst.moraResin).toBe(20);
    expect(charEst.totalResin).toBe(190);

    const charLive = estimateCharacterBuildResin(charBuild, {
      boss_drop: 5,
      mora: 60_000,
    });
    expect(charLive.totalResin).toBe(90);
    expect(charLive.days).toBeCloseTo(0.5, 5);

    const weaponBuild = makeWeaponBuild({
      completed: false,
      core_materials: [
        makeMaterial("weapon_domain_t2", 5, 2, { key: "t2" }),
        makeMaterial("weapon_domain_t3", 14, 0, { key: "t3" }),
        makeMaterial("weapon_domain_t4", 14, 0, { key: "t4" }),
        makeMaterial("weapon_domain_t5", 6, 0, { key: "t5" }),
      ],
      extra_materials: [
        makeMaterial("elite_t2", 23, 0, { key: "elite", tier: "extra" }),
        makeMaterial("weapon_exp_ore", 907, 100, {
          key: "mystic_ore",
          tier: "extra",
        }),
        makeMaterial("mora", 1_131_445, 50_000, { key: "mora", tier: "extra" }),
      ],
    });

    const weaponEst = estimateWeaponBuildResin(weaponBuild);
    expect(weaponEst.weaponDomainResin).toBe(700);
    expect(weaponEst.moraResin).toBe(380);
    expect(weaponEst.totalResin).toBe(1080);
    expect(weaponEst.days).toBeCloseTo(6, 5);
    expect(weaponEst.mysticOreRemaining).toBe(807);
    expect(formatResinEta(weaponEst.totalResin)).toBe("~1,080 Resin · ~6.0d");
  });
});

describe("formatResinEta & formatMinutesToHM", () => {
  it("formats zero and positive Resin ETAs cleanly", () => {
    expect(formatResinEta(0)).toBe("0 Resin");
    expect(formatResinEta(-40)).toBe("0 Resin");
    expect(formatResinEta(180)).toBe("~180 Resin · ~1.0d");
    expect(formatResinEta(1080)).toBe("~1,080 Resin · ~6.0d");
  });

  it("formats seconds into compact Xh YYm or Xm strings", () => {
    expect(formatMinutesToHM(0)).toBe("0m");
    expect(formatMinutesToHM(-120)).toBe("0m");
    expect(formatMinutesToHM(540)).toBe("9m");
    expect(formatMinutesToHM(3600)).toBe("1h 00m");
    expect(formatMinutesToHM(3840)).toBe("1h 04m");
    expect(formatMinutesToHM(8640)).toBe("2h 24m");
  });
});

describe("getResinSpendingBreakdown", () => {
  it("computes breakdown and time to next 40-Resin milestone for normal resin (142/200)", () => {
    const res = getResinSpendingBreakdown(142, 200, 480);
    expect(res).toEqual({
      effectiveResin: 142,
      maxResin: 200,
      isCapped: false,
      condensed: 3,
      domains: 7,
      worldBosses: 3,
      weeklyBosses: 4,
      secondsToNext40: 8640, // 480 + 17 * 480 (2h 24m)
      next40Target: 160,
    });

    // Mid-tick secondsToNext (240s remaining for current resin)
    const midTick = getResinSpendingBreakdown(152, 200, 240);
    expect(midTick.next40Target).toBe(160);
    expect(midTick.secondsToNext40).toBe(3600); // 240 + 7 * 480 (1h 00m)
  });

  it("advances to the next 40-Resin milestone when effectiveResin is an exact multiple of 40 (160/200)", () => {
    const res = getResinSpendingBreakdown(160, 200, 480);
    expect(res).toEqual({
      effectiveResin: 160,
      maxResin: 200,
      isCapped: false,
      condensed: 4,
      domains: 8,
      worldBosses: 4,
      weeklyBosses: 5,
      secondsToNext40: 40 * 480, // 19,200s to reach 200
      next40Target: 200,
    });
  });

  it("returns null milestone fields when capped at maxResin (200/200)", () => {
    const res = getResinSpendingBreakdown(200, 200, 0);
    expect(res).toEqual({
      effectiveResin: 200,
      maxResin: 200,
      isCapped: true,
      condensed: 5,
      domains: 10,
      worldBosses: 5,
      weeklyBosses: 6,
      secondsToNext40: null,
      next40Target: null,
    });
  });

  it("preserves overflow counts while keeping secondsToNext40 and next40Target null (215/200)", () => {
    const res = getResinSpendingBreakdown(215, 200, 0);
    expect(res).toEqual({
      effectiveResin: 215,
      maxResin: 200,
      isCapped: true,
      condensed: 5,
      domains: 10,
      worldBosses: 5,
      weeklyBosses: 7,
      secondsToNext40: null,
      next40Target: null,
    });
  });

  it("clamps negative inputs and handles zero secondsToNext below cap", () => {
    const zeroNext = getResinSpendingBreakdown(159, 200, 0);
    expect(zeroNext.next40Target).toBe(160);
    expect(zeroNext.secondsToNext40).toBe(480);

    const clamped = getResinSpendingBreakdown(-10, 0, -30);
    expect(clamped.effectiveResin).toBe(0);
    expect(clamped.maxResin).toBe(1);
    expect(clamped.isCapped).toBe(false);
    expect(clamped.next40Target).toBe(1);
    expect(clamped.secondsToNext40).toBe(480);
  });
});
