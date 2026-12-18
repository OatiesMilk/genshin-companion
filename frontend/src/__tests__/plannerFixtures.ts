import type {
  CharacterBuildResponse,
  PlannerTodayResponse,
  WeaponBuildResponse,
} from "../types/api";

export function makeWeaponBuild(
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

export function makeCharacterBuild(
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

export function makeToday(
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
