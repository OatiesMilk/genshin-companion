import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PlannerPanel } from "../components/PlannerPanel";
import { api, ApiError } from "../lib/api";
import { buildPlannerTargetsByDomainId } from "../lib/m4Helpers";
import {
  createWeaponBuildDraft,
  filterRosterWeapons,
  getScopedBuildKey,
  getScopedMaterialKey,
  getWeaponInstanceId,
  getWeaponMaterialStepSize,
  normalizeWeaponBuildDraft,
  resolveFilterOnOpenForm,
  setWeaponDraftCurrentLevel,
  setWeaponDraftTargetLevel,
  toggleWeaponDraftCurrentAscended,
  toggleWeaponDraftTargetAscended,
  toWeaponBuildCreateRequest,
  toWeaponCalculateRequest,
  WEAPON_RARITY_FILTERS,
  WEAPON_TYPE_FILTERS,
} from "../lib/m5Helpers";
import type {
  CharacterBuildResponse,
  DomainScheduleItem,
  FarmingGoalResponse,
  PlannerTodayResponse,
  RosterWeapon,
  WeaponBuildResponse,
  WeaponCalculateResponse,
  WeaponRosterResponse,
} from "../types/api";

function makeRosterWeapon(
  overrides: Partial<RosterWeapon> = {}
): RosterWeapon {
  return {
    key: "favonius_sword",
    name: "Favonius Sword",
    rarity: 4,
    weapon_type: "Sword",
    owned: true,
    current_level: 80,
    refinement: 5,
    equipped_by: "Bennett",
    material_series: "Decarabian",
    domain_name: "Cecilia Garden",
    domain_region: "Mondstadt",
    open_days: ["Monday", "Thursday", "Sunday"],
    open_today: true,
    domain_materials: [
      "Tile of Decarabian's Tower",
      "Debris of Decarabian's City",
      "Fragment of Decarabian's Epic",
      "Scattered Piece of Decarabian's Dream",
    ],
    elite_materials: [
      "Heavy Horn",
      "Black Bronze Horn",
      "Black Crystal Horn",
    ],
    common_materials: [
      "Firm Arrowhead",
      "Sharp Arrowhead",
      "Weathered Arrowhead",
    ],
    substat: "Energy Recharge",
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
    core_materials: [
      {
        key: "dross_of_pure_sacred_dewdrop",
        name: "Dross of Pure Sacred Dewdrop",
        category: "weapon_domain_t2",
        tier: "core",
        required: 5,
        owned: 2,
        map_material_key: null,
      },
      {
        key: "sublimation_of_pure_sacred_dewdrop",
        name: "Sublimation of Pure Sacred Dewdrop",
        category: "weapon_domain_t3",
        tier: "core",
        required: 14,
        owned: 0,
        map_material_key: null,
      },
      {
        key: "spring_of_pure_sacred_dewdrop",
        name: "Spring of Pure Sacred Dewdrop",
        category: "weapon_domain_t4",
        tier: "core",
        required: 14,
        owned: 0,
        map_material_key: null,
      },
      {
        key: "essence_of_pure_sacred_dewdrop",
        name: "Essence of Pure Sacred Dewdrop",
        category: "weapon_domain_t5",
        tier: "core",
        required: 6,
        owned: 0,
        map_material_key: null,
      },
    ],
    extra_materials: [
      {
        key: "drop_of_tainted_water",
        name: "Drop of Tainted Water",
        category: "elite_t2",
        tier: "extra",
        required: 23,
        owned: 0,
        map_material_key: null,
      },
      {
        key: "mystic_enhancement_ore",
        name: "Mystic Enhancement Ore",
        category: "weapon_exp_ore",
        tier: "extra",
        required: 907,
        owned: 100,
        map_material_key: null,
      },
      {
        key: "mora",
        name: "Mora",
        category: "mora",
        tier: "extra",
        required: 1131445,
        owned: 50000,
        map_material_key: null,
      },
    ],
    estimated_resin: 560,
    total_mora: 1131445,
    total_exp: 9064450,
    completed: false,
    created_at: "2026-12-09T00:00:00Z",
    updated_at: "2026-12-09T00:00:00Z",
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
    current_level: 80,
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
    core_materials: [
      {
        key: "lakelight_lily",
        name: "Lakelight Lily",
        category: "local_specialty",
        tier: "core",
        required: 60,
        owned: 10,
        map_material_key: "lakelight_lily",
      },
    ],
    extra_materials: [
      {
        key: "mora",
        name: "Mora",
        category: "mora",
        tier: "extra",
        required: 1000000,
        owned: 0,
        map_material_key: null,
      },
    ],
    estimated_resin: 900,
    completed: false,
    created_at: "2026-12-09T00:00:00Z",
    updated_at: "2026-12-09T00:00:00Z",
    ...overrides,
  };
}

function makeToday(
  overrides: Partial<PlannerTodayResponse> = {}
): PlannerTodayResponse {
  return {
    server_timezone: "UTC+8",
    server_time: "2026-12-09T12:00:00+08:00",
    server_day: "Tuesday",
    is_sunday_all_open: false,
    next_daily_reset_at: "2026-12-10T04:00:00+08:00",
    next_weekly_reset_at: "2026-12-14T04:00:00+08:00",
    daily_reset_in_seconds: 57600,
    weekly_reset_in_seconds: 403200,
    open_domains: [
      {
        id: "talent_fontaine_justice",
        domain_name: "Pale Forgotten Glory",
        region: "Fontaine",
        category: "talent",
        series_name: "Justice",
        materials: [
          "Teachings of Justice",
          "Guide to Justice",
          "Philosophies of Justice",
        ],
        schedule_days: ["Tuesday", "Friday", "Sunday"],
      },
      {
        id: "weapon_fontaine_pure_sacred_dewdrop",
        domain_name: "Echoes of the Deep Tides",
        region: "Fontaine",
        category: "weapon",
        series_name: "Pure Sacred Dewdrop",
        materials: [
          "Dross of Pure Sacred Dewdrop",
          "Sublimation of Pure Sacred Dewdrop",
          "Spring of Pure Sacred Dewdrop",
          "Essence of Pure Sacred Dewdrop",
        ],
        schedule_days: ["Tuesday", "Friday", "Sunday"],
      },
    ],
    active_goals: [],
    ...overrides,
  };
}

describe("M5 API client contract", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("calls all M5 weapon planner endpoints with expected methods, paths, and payloads", async () => {
    const weaponRosterResp: WeaponRosterResponse = {
      weapons: [makeRosterWeapon()],
      equipped_count: 1,
      catalog_total_count: 1,
      total_count: 1,
      is_mock: true,
      stale: false,
      roster_source: "mock",
      fetched_at: "2026-12-09T00:00:00Z",
      error: null,
    };

    const calcResp: WeaponCalculateResponse = {
      weapon_key: "splendor_of_tranquil_waters",
      weapon_name: "Splendor of Tranquil Waters",
      weapon_type: "Sword",
      rarity: 5,
      material_series: "Pure Sacred Dewdrop",
      domain_name: "Echoes of the Deep Tides",
      domain_region: "Fontaine",
      open_days: ["Tuesday", "Friday", "Sunday"],
      open_today: true,
      current_level: 80,
      current_ascended: false,
      target_level: 90,
      target_ascended: false,
      core_materials: [],
      extra_materials: [],
      estimated_resin: 120,
      total_mora: 436477,
      total_exp: 3714775,
      mystic_ores_required: 372,
    };

    const buildResp = makeWeaponBuild();

    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";

        if (
          url === "/api/planner/weapons/roster?refresh=true" &&
          method === "GET"
        ) {
          return new Response(JSON.stringify(weaponRosterResp), { status: 200 });
        }
        if (url === "/api/planner/weapons/roster" && method === "GET") {
          return new Response(JSON.stringify(weaponRosterResp), { status: 200 });
        }
        if (url === "/api/planner/weapons/calculate" && method === "POST") {
          return new Response(JSON.stringify(calcResp), { status: 200 });
        }
        if (
          url === "/api/planner/weapons/builds?completed=false" &&
          method === "GET"
        ) {
          return new Response(JSON.stringify([buildResp]), { status: 200 });
        }
        if (url === "/api/planner/weapons/builds" && method === "GET") {
          return new Response(JSON.stringify([buildResp]), { status: 200 });
        }
        if (url === "/api/planner/weapons/builds" && method === "POST") {
          return new Response(JSON.stringify(buildResp), { status: 201 });
        }
        if (url === "/api/planner/weapons/builds/1" && method === "PATCH") {
          return new Response(
            JSON.stringify({ ...buildResp, equipped_by: null, completed: true }),
            { status: 200 }
          );
        }
        if (
          url ===
            "/api/planner/weapons/builds/1/materials/dross_of_pure_sacred_dewdrop" &&
          method === "PATCH"
        ) {
          return new Response(JSON.stringify(buildResp), { status: 200 });
        }
        if (url === "/api/planner/weapons/builds/1" && method === "DELETE") {
          return new Response(null, { status: 204 });
        }

        return new Response(JSON.stringify({ detail: "Not found" }), {
          status: 404,
          statusText: "Not Found",
        });
      }
    );

    vi.stubGlobal("fetch", fetchMock);

    const roster = await api.getWeaponRoster(true);
    expect(roster.equipped_count).toBe(1);

    const rosterDefault = await api.getWeaponRoster();
    expect(rosterDefault.catalog_total_count).toBe(1);

    const calc = await api.calculateWeaponAscension({
      weapon_key: "splendor_of_tranquil_waters",
      current_level: 80,
      current_ascended: false,
      target_level: 90,
      target_ascended: false,
    });
    expect(calc.estimated_resin).toBe(120);
    expect(calc.mystic_ores_required).toBe(372);

    const activeBuilds = await api.getWeaponBuilds(false);
    expect(activeBuilds).toHaveLength(1);

    const allBuilds = await api.getWeaponBuilds();
    expect(allBuilds).toHaveLength(1);

    const created = await api.createWeaponBuild({
      weapon_key: "splendor_of_tranquil_waters",
      is_prefarm: false,
      equipped_by: "Furina",
      refinement: 1,
      current_level: 1,
      current_ascended: false,
      target_level: 90,
      target_ascended: false,
    });
    expect(created.id).toBe(1);

    const patched = await api.updateWeaponBuild(1, {
      equipped_by: null,
      completed: true,
    });
    expect(patched.equipped_by).toBeNull();
    expect(patched.completed).toBe(true);
    const patchCall = fetchMock.mock.calls.find(
      ([u, init]) =>
        String(u) === "/api/planner/weapons/builds/1" && init?.method === "PATCH"
    );
    expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({
      equipped_by: null,
      completed: true,
    });

    await api.updateWeaponBuildMaterial(
      1,
      "dross_of_pure_sacred_dewdrop",
      5
    );
    const matPatchCall = fetchMock.mock.calls.find(
      ([u]) =>
        String(u) ===
        "/api/planner/weapons/builds/1/materials/dross_of_pure_sacred_dewdrop"
    );
    expect(JSON.parse(String(matPatchCall?.[1]?.body))).toEqual({
      owned_count: 5,
    });

    await expect(api.deleteWeaponBuild(1)).resolves.toBeUndefined();
    await expect(api.deleteWeaponBuild(999)).rejects.toThrow(ApiError);
  });
});

describe("M5 weapon filtering, multi-copy Pre-Farm dedupe & drafts", () => {
  const weapons: RosterWeapon[] = [
    makeRosterWeapon({
      key: "favonius_sword",
      name: "Favonius Sword",
      rarity: 4,
      weapon_type: "Sword",
      owned: true,
      current_level: 80,
      refinement: 5,
      equipped_by: "Bennett",
      material_series: "Decarabian",
      domain_name: "Cecilia Garden",
    }),
    makeRosterWeapon({
      key: "favonius_sword",
      name: "Favonius Sword",
      rarity: 4,
      weapon_type: "Sword",
      owned: true,
      current_level: 50,
      refinement: 2,
      equipped_by: "Traveler",
      material_series: "Decarabian",
      domain_name: "Cecilia Garden",
    }),
    makeRosterWeapon({
      key: "staff_of_homa",
      name: "Staff of Homa",
      rarity: 5,
      weapon_type: "Polearm",
      owned: true,
      current_level: 90,
      refinement: 1,
      equipped_by: "Zhongli",
      material_series: "Aerosiderite",
      domain_name: "Hidden Palace of Lianshan Formula",
    }),
    makeRosterWeapon({
      key: "mistsplitter_reforged",
      name: "Mistsplitter Reforged",
      rarity: 5,
      weapon_type: "Sword",
      owned: false,
      current_level: 1,
      refinement: 1,
      equipped_by: null,
      material_series: "Distant Sea",
      domain_name: "Court of Flowing Sand",
    }),
  ];

  it("exposes expected type and rarity filter constants", () => {
    expect(WEAPON_TYPE_FILTERS).toEqual([
      "All",
      "Sword",
      "Claymore",
      "Polearm",
      "Catalyst",
      "Bow",
    ]);
    expect(WEAPON_RARITY_FILTERS).toEqual(["All", 5, 4]);
  });

  it("preserves multiple equipped copies in owned mode and deduplicates by key in prefarm mode", () => {
    const owned = filterRosterWeapons(weapons, { mode: "owned" });
    expect(owned).toHaveLength(3);
    expect(owned.map(getWeaponInstanceId)).toEqual([
      "favonius_sword:Bennett",
      "favonius_sword:Traveler",
      "staff_of_homa:Zhongli",
    ]);

    const prefarm = filterRosterWeapons(weapons, { mode: "prefarm" });
    expect(prefarm).toHaveLength(3);
    expect(prefarm.map((w) => w.key)).toEqual([
      "favonius_sword",
      "staff_of_homa",
      "mistsplitter_reforged",
    ]);
  });

  it("filters by weapon type, rarity, and search across name, equipped_by, series, and domain", () => {
    expect(
      filterRosterWeapons(weapons, {
        mode: "prefarm",
        weaponType: "Sword",
        rarity: 5,
      }).map((w) => w.key)
    ).toEqual(["mistsplitter_reforged"]);

    expect(
      filterRosterWeapons(weapons, {
        mode: "owned",
        search: "traveler",
      }).map(getWeaponInstanceId)
    ).toEqual(["favonius_sword:Traveler"]);

    expect(
      filterRosterWeapons(weapons, {
        mode: "owned",
        search: "aerosiderite",
      }).map((w) => w.key)
    ).toEqual(["staff_of_homa"]);

    expect(
      filterRosterWeapons(weapons, {
        mode: "prefarm",
        search: "flowing sand",
      }).map((w) => w.key)
    ).toEqual(["mistsplitter_reforged"]);
  });

  it("initializes owned vs pre-farm weapon drafts accurately", () => {
    const ownedDraft = createWeaponBuildDraft(weapons[1], "owned");
    expect(ownedDraft).toEqual({
      weapon_key: "favonius_sword",
      is_prefarm: false,
      equipped_by: "Traveler",
      refinement: 2,
      current_level: 50,
      current_ascended: false,
      target_level: 90,
      target_ascended: false,
    });

    // Even if user selects an already-owned weapon in Pre-Farm mode (to pre-farm a 2nd copy),
    // it resets to Lv 1, R1, equipped_by: null, is_prefarm: true.
    const prefarmSecondCopy = createWeaponBuildDraft(weapons[0], "prefarm");
    expect(prefarmSecondCopy).toEqual({
      weapon_key: "favonius_sword",
      is_prefarm: true,
      equipped_by: null,
      refinement: 1,
      current_level: 1,
      current_ascended: false,
      target_level: 90,
      target_ascended: false,
    });
  });

  it("enforces 20/40/50/60/70/80 boundary sync and 80+ -> 80 guard without 422 states", () => {
    let draft = createWeaponBuildDraft(weapons[0], "owned"); // Lv 80 -> 90
    draft = setWeaponDraftTargetLevel(draft, 80); // 80 -> 80
    expect(draft.target_level).toBe(80);

    // Toggling current_ascended=true at 80->80 must auto-sync target_ascended=true
    draft = toggleWeaponDraftCurrentAscended(draft, true);
    expect(draft.current_ascended).toBe(true);
    expect(draft.target_ascended).toBe(true);

    // Toggling target_ascended=false while 80+ -> 80+ must clear current_ascended=false
    draft = toggleWeaponDraftTargetAscended(draft, false);
    expect(draft.target_ascended).toBe(false);
    expect(draft.current_ascended).toBe(false);

    // Leaving a boundary level clears the ascended flag automatically
    draft = setWeaponDraftCurrentLevel(draft, 70);
    draft = toggleWeaponDraftCurrentAscended(draft, true);
    expect(draft.current_ascended).toBe(true);
    draft = setWeaponDraftCurrentLevel(draft, 71);
    expect(draft.current_ascended).toBe(false);

    draft = setWeaponDraftTargetLevel(draft, 80);
    draft = toggleWeaponDraftTargetAscended(draft, true);
    expect(draft.target_ascended).toBe(true);
    draft = setWeaponDraftTargetLevel(draft, 85);
    expect(draft.target_ascended).toBe(false);

    // Direct normalize & request serialization guard against raw 80+ -> 80 inputs
    const unsafeNormalized = normalizeWeaponBuildDraft({
      ...draft,
      current_level: 80,
      current_ascended: true,
      target_level: 80,
      target_ascended: false,
    });
    expect(unsafeNormalized.target_ascended).toBe(true);

    const calcReq = toWeaponCalculateRequest({
      ...draft,
      current_level: 75,
      current_ascended: true,
      target_level: 82,
      target_ascended: true,
    });
    expect(calcReq.current_ascended).toBe(false);
    expect(calcReq.target_ascended).toBe(false);

    const createReq = toWeaponBuildCreateRequest({
      ...draft,
      is_prefarm: true,
      equipped_by: "Ignored",
    });
    expect(createReq.equipped_by).toBeNull();
  });
});

describe("M5 unified domain highlighting & hub state helpers", () => {
  it("highlights weapon domains for active weapon builds while ignoring completed ones and keeping 3-arg compatibility", () => {
    const domains: DomainScheduleItem[] = makeToday().open_domains;
    const charBuild = makeCharacterBuild({ completed: false });
    const activeWeapon = makeWeaponBuild({
      id: 1,
      weapon_name: "Splendor of Tranquil Waters",
      completed: false,
    });
    const completedWeapon = makeWeaponBuild({
      id: 2,
      weapon_name: "Completed Sword",
      completed: true,
    });
    const goals: FarmingGoalResponse[] = [];

    // 3-arg call still works (M4 backwards compatibility)
    const m4Only = buildPlannerTargetsByDomainId(goals, [charBuild], domains);
    expect(m4Only.get("talent_fontaine_justice")).toEqual(["Furina"]);
    expect(m4Only.has("weapon_fontaine_pure_sacred_dewdrop")).toBe(false);

    // 4-arg call includes active weapon builds for matching weapon domains
    const unified = buildPlannerTargetsByDomainId(goals, [charBuild], domains, [
      activeWeapon,
      completedWeapon,
    ]);
    expect(unified.get("talent_fontaine_justice")).toEqual(["Furina"]);
    expect(unified.get("weapon_fontaine_pure_sacred_dewdrop")).toEqual([
      "Splendor of Tranquil Waters",
    ]);
  });

  it("namespaces build and material state keys and auto-switches filter on open form", () => {
    expect(getScopedBuildKey("char", 1)).not.toBe(
      getScopedBuildKey("weapon", 1)
    );
    expect(getScopedMaterialKey("char", 1, "mora")).not.toBe(
      getScopedMaterialKey("weapon", 1, "mora")
    );

    expect(resolveFilterOnOpenForm("weapons", "characters")).toBe(
      "characters"
    );
    expect(resolveFilterOnOpenForm("characters", "weapons")).toBe("weapons");
    expect(resolveFilterOnOpenForm("characters", "custom")).toBe("custom");
    expect(resolveFilterOnOpenForm("all", "weapons")).toBe("all");
    expect(resolveFilterOnOpenForm("weapons", "weapons")).toBe("weapons");
  });

  it("computes weapon material step sizes per spec", () => {
    expect(getWeaponMaterialStepSize({ category: "mora", required: 1131445 })).toBe(
      10_000
    );
    expect(getWeaponMaterialStepSize({ category: "mora", required: 50_000 })).toBe(
      1
    );
    expect(
      getWeaponMaterialStepSize({ category: "weapon_exp_ore", required: 907 })
    ).toBe(10);
    expect(
      getWeaponMaterialStepSize({ category: "weapon_exp_ore", required: 42 })
    ).toBe(1);
    expect(
      getWeaponMaterialStepSize({ category: "weapon_domain_t2", required: 5 })
    ).toBe(1);
  });
});

describe("M5 Unified Build Planner UI rendering", () => {
  it("renders unified Build Planner without legacy Quick Weapon section and preserves optional M5 props backwards compatibility", () => {
    const html = renderToStaticMarkup(
      createElement(PlannerPanel, {
        today: makeToday(),
        catalog: null,
        goals: [],
        loading: false,
        onCreateGoal: async () => {},
        onUpdateGoal: async () => {},
        onDeleteGoal: async () => {},
      })
    );

    expect(html).toContain("Build Planner");
    expect(html).not.toContain("Quick Weapon &amp; Custom Goals");
    expect(html).not.toContain("Quick Weapon & Custom Goals");
    expect(html).toContain(">Add<");
    expect(html).toContain("Build Planner Filter");
    expect(html).toContain("Weapons");
    expect(html).toContain("Custom");
    expect(html).toContain("All");
    expect(html).toContain("Chars");
    expect(html).toContain("Weapons");
    expect(html).toContain("Custom");
  });

  it("renders Character Build #1 and Weapon Build #1 together without ID collision, with always-visible Domain T2-T5 sliders, Max, click-to-type, and collapsible extras drawer", () => {
    const charBuild = makeCharacterBuild({ id: 1 });
    const weaponBuild = makeWeaponBuild({ id: 1 });

    const html = renderToStaticMarkup(
      createElement(PlannerPanel, {
        today: makeToday(),
        catalog: null,
        goals: [],
        loading: false,
        onCreateGoal: async () => {},
        onUpdateGoal: async () => {},
        onDeleteGoal: async () => {},
        builds: [charBuild],
        weaponBuilds: [weaponBuild],
      })
    );

    // Distinct scoped card attributes even when both have id === 1
    expect(html).toContain('data-build-card="char:1"');
    expect(html).toContain('data-build-card="weapon:1"');

    // Weapon Build Card header badges
    expect(html).toContain("Splendor of Tranquil Waters");
    expect(html).toContain("5★");
    expect(html).toContain("Sword");
    expect(html).toContain("R1");
    expect(html).toContain("On Furina");
    expect(html).toContain("Open Today");
    expect(html).toContain("~1,080 Resin · ~6.0d");

    // Domain T2-T5 rows with required < 15 (5, 14, 14, 6) STILL render sliders, Max button, +/- and click-to-type
    expect(html).toContain(
      'aria-label="Dross of Pure Sacred Dewdrop progress slider"'
    );
    expect(html).toContain(
      'aria-label="Essence of Pure Sacred Dewdrop progress slider"'
    );
    expect(html).toContain('title="Set Dross of Pure Sacred Dewdrop to 5"');
    expect(html).toContain('title="Click to type exact amount"');
    expect(html).toContain("2/5");
    expect(html).toContain("0/6");

    // Collapsible extras drawer toggle inside Weapon Build Card
    expect(html).toContain("Elite Drops, Common Drops, Ore &amp; Mora");
    expect(html).toContain("3 items");
    // Extras drawer starts collapsed by default
    expect(html).not.toContain("Drop of Tainted Water");
  });

  it("renders all four domain material tiers (T2-T5) even on partial-range weapon builds with zero requirements", () => {
    const partialBuild = makeWeaponBuild({
      id: 2,
      weapon_key: "staff_of_homa",
      weapon_name: "Staff of Homa",
      current_level: 20,
      current_ascended: false,
      target_level: 20,
      target_ascended: true,
      core_materials: [
        {
          key: "grain_of_aerosiderite",
          name: "Grain of Aerosiderite",
          category: "weapon_domain_t2",
          tier: "core",
          required: 5,
          owned: 0,
          map_material_key: null,
        },
        {
          key: "piece_of_aerosiderite",
          name: "Piece of Aerosiderite",
          category: "weapon_domain_t3",
          tier: "core",
          required: 0,
          owned: 0,
          map_material_key: null,
        },
        {
          key: "bit_of_aerosiderite",
          name: "Bit of Aerosiderite",
          category: "weapon_domain_t4",
          tier: "core",
          required: 0,
          owned: 0,
          map_material_key: null,
        },
        {
          key: "chunk_of_aerosiderite",
          name: "Chunk of Aerosiderite",
          category: "weapon_domain_t5",
          tier: "core",
          required: 0,
          owned: 0,
          map_material_key: null,
        },
      ],
    });

    const html = renderToStaticMarkup(
      createElement(PlannerPanel, {
        today: makeToday(),
        catalog: null,
        goals: [],
        loading: false,
        onCreateGoal: async () => {},
        onUpdateGoal: async () => {},
        onDeleteGoal: async () => {},
        builds: [],
        weaponBuilds: [partialBuild],
      })
    );

    expect(html).toContain("Grain of Aerosiderite");
    expect(html).toContain("Piece of Aerosiderite");
    expect(html).toContain("Bit of Aerosiderite");
    expect(html).toContain("Chunk of Aerosiderite");
    expect(html).toContain("0/5");
    expect(html).toContain("0/0");
  });
});
