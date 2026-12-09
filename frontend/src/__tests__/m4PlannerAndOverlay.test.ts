import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../lib/api";
import {
  buildPlannerTargetsByDomainId,
  createBuildDraftFromCharacter,
  filterRosterCharacters,
  formatGroupedNodeCount,
  formatLevelWithAscension,
  getExpiredOverlayNodeIds,
  getGroupedTimerExpiryTriggerKey,
  getOverlayExpiryTriggerKey,
  getOverlayRemainingSummary,
  getRemainingMaterialCount,
  isAscensionBoundary,
  isGroupedMaterialTimer,
  refreshOverlayThenTimers,
  toCalculateRequest,
} from "../lib/m4Helpers";
import type {
  AscensionCalculateResponse,
  CharacterBuildResponse,
  DomainScheduleItem,
  MaterialNodeActionResponse,
  MaterialOverlayResponse,
  PlannerRosterResponse,
  RosterCharacter,
  TimerResponse,
} from "../types/api";

function makeRosterChar(
  overrides: Partial<RosterCharacter> = {}
): RosterCharacter {
  return {
    key: "furina",
    name: "Furina",
    element: "Hydro",
    rarity: 5,
    weapon_type: "Sword",
    region: "Fontaine",
    owned: true,
    current_level: 80,
    talent_series: "Justice",
    talent_domain: "Pale Forgotten Glory",
    open_days: ["Tuesday", "Friday", "Sunday"],
    open_today: true,
    specialty_key: "lakelight_lily",
    specialty_name: "Lakelight Lily",
    boss_drop_key: "water_that_failed_to_transcend",
    boss_drop_name: "Water That Failed To Transcend",
    boss_key: "hydro_tulpa",
    boss_name: "Hydro Tulpa",
    weekly_boss_key: "lightless_mass",
    weekly_boss_name: "Lightless Mass",
    weekly_boss_domain: "Shadow of Another World",
    gem_prefix: "Varunada Lazurite",
    talent_books: [
      "Teachings of Justice",
      "Guide to Justice",
      "Philosophies of Justice",
    ],
    mob_drop_series: [
      "Whopperflower Nectar",
      "Shimmering Nectar",
      "Energy Nectar",
    ],
    ...overrides,
  };
}

function makeOverlay(
  overrides: Partial<MaterialOverlayResponse> = {}
): MaterialOverlayResponse {
  return {
    material_key: "lakelight_lily",
    material_name: "Lakelight Lily",
    category: "local_specialty",
    respawn_seconds: 172800,
    total_count: 3,
    remaining_count: 2,
    collected_count: 1,
    active_timer: null,
    nodes: [
      {
        node_id: "node_1",
        material_key: "lakelight_lily",
        x: -1500,
        y: 900,
        region: "Fontaine",
        description: "Near Erinnyes Forest pond",
        collected: true,
        collected_at: "2026-12-09T00:00:00Z",
        respawn_at: "2026-12-11T00:00:00Z",
      },
      {
        node_id: "node_2",
        material_key: "lakelight_lily",
        x: -1480,
        y: 920,
        region: "Fontaine",
        description: "Weeping Willow shore",
        collected: false,
        collected_at: null,
        respawn_at: null,
      },
      {
        node_id: "node_3",
        material_key: "lakelight_lily",
        x: -1460,
        y: 880,
        region: "Fontaine",
        description: "Loch Urania bank",
        collected: false,
        collected_at: null,
        respawn_at: null,
      },
    ],
    ...overrides,
  };
}

function makeBuild(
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
        owned: 12,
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
        owned: 250000,
        map_material_key: null,
      },
    ],
    estimated_resin: 1240,
    completed: false,
    created_at: "2026-12-09T00:00:00Z",
    updated_at: "2026-12-09T00:00:00Z",
    ...overrides,
  };
}

describe("M4 API client contract", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("calls all M4 planner and map material endpoints with expected methods, paths, and payloads", async () => {
    const rosterResp: PlannerRosterResponse = {
      characters: [makeRosterChar()],
      owned_count: 1,
      total_count: 1,
      is_mock: true,
      stale: false,
      roster_source: "mock",
      fetched_at: "2026-12-09T00:00:00Z",
      error: null,
    };

    const calcResp: AscensionCalculateResponse = {
      character_key: "furina",
      character_name: "Furina",
      element: "Hydro",
      rarity: 5,
      region: "Fontaine",
      talent_series: "Justice",
      talent_domain: "Pale Forgotten Glory",
      open_days: ["Tuesday", "Friday", "Sunday"],
      open_today: true,
      current_level: 80,
      current_ascended: false,
      target_level: 90,
      normal_current: 1,
      normal_target: 9,
      skill_current: 1,
      skill_target: 9,
      burst_current: 1,
      burst_target: 9,
      core_materials: [],
      extra_materials: [],
      estimated_resin: 900,
      total_mora: 1000000,
      total_exp: 3423125,
    };

    const buildResp = makeBuild();
    const overlayResp = makeOverlay();
    const nodeActionResp: MaterialNodeActionResponse = {
      node: overlayResp.nodes[0],
      overlay: overlayResp,
      timer: {
        id: 10,
        label: "Lakelight Lily",
        category: "local_specialty",
        duration_seconds: 172800,
        started_at: "2026-12-09T00:00:00Z",
        expires_at: "2026-12-11T00:00:00Z",
        material_key: "lakelight_lily",
        harvested_count: 1,
      },
      updated_build_ids: [1],
      already_collected: false,
    };

    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";

        if (url === "/api/planner/roster?refresh=true" && method === "GET") {
          return new Response(JSON.stringify(rosterResp), { status: 200 });
        }
        if (url === "/api/planner/calculate" && method === "POST") {
          return new Response(JSON.stringify(calcResp), { status: 200 });
        }
        if (url === "/api/planner/builds?completed=false" && method === "GET") {
          return new Response(JSON.stringify([buildResp]), { status: 200 });
        }
        if (url === "/api/planner/builds" && method === "POST") {
          return new Response(JSON.stringify(buildResp), { status: 201 });
        }
        if (url === "/api/planner/builds/1" && method === "PATCH") {
          return new Response(
            JSON.stringify({ ...buildResp, completed: true }),
            { status: 200 }
          );
        }
        if (
          url === "/api/planner/builds/1/materials/lakelight_lily" &&
          method === "PATCH"
        ) {
          return new Response(JSON.stringify(buildResp), { status: 200 });
        }
        if (url === "/api/planner/builds/1" && method === "DELETE") {
          return new Response(null, { status: 204 });
        }
        if (url === "/api/map/materials/lakelight_lily" && method === "GET") {
          return new Response(JSON.stringify(overlayResp), { status: 200 });
        }
        if (
          url === "/api/map/materials/lakelight_lily/nodes/node_2/collect" &&
          method === "POST"
        ) {
          return new Response(JSON.stringify(nodeActionResp), { status: 200 });
        }
        if (
          url === "/api/map/materials/lakelight_lily/nodes/node_1/uncollect" &&
          method === "POST"
        ) {
          return new Response(JSON.stringify(nodeActionResp), { status: 200 });
        }

        return new Response(JSON.stringify({ detail: "Not found" }), {
          status: 404,
          statusText: "Not Found",
        });
      }
    );

    vi.stubGlobal("fetch", fetchMock);

    const roster = await api.getRoster(true);
    expect(roster.owned_count).toBe(1);

    const calc = await api.calculateAscension({
      character_key: "furina",
      current_level: 80,
      current_ascended: false,
      target_level: 90,
    });
    expect(calc.estimated_resin).toBe(900);

    const builds = await api.getBuilds(false);
    expect(builds).toHaveLength(1);

    const created = await api.createBuild({
      character_key: "furina",
      is_prefarm: false,
      current_level: 80,
      current_ascended: false,
      target_level: 90,
    });
    expect(created.id).toBe(1);

    const patched = await api.updateBuild(1, { completed: true });
    expect(patched.completed).toBe(true);

    await api.updateBuildMaterial(1, "lakelight_lily", 25);
    const matPatchCall = fetchMock.mock.calls.find(
      ([u]) => String(u) === "/api/planner/builds/1/materials/lakelight_lily"
    );
    expect(JSON.parse(String(matPatchCall?.[1]?.body))).toEqual({
      owned_count: 25,
    });

    await expect(api.deleteBuild(1)).resolves.toBeUndefined();

    const overlay = await api.getMaterialOverlay("lakelight_lily");
    expect(overlay.remaining_count).toBe(2);

    const collectRes = await api.collectMaterialNode("lakelight_lily", "node_2");
    expect(collectRes.updated_build_ids).toEqual([1]);

    const uncollectRes = await api.uncollectMaterialNode(
      "lakelight_lily",
      "node_1"
    );
    expect(uncollectRes.timer?.harvested_count).toBe(1);

    await expect(api.getMaterialOverlay("unknown")).rejects.toThrow(ApiError);
  });
});

describe("M4 roster defaults, search/filter, and 80/80+ boundary helpers", () => {
  const roster: RosterCharacter[] = [
    makeRosterChar({
      key: "furina",
      name: "Furina",
      element: "Hydro",
      owned: true,
      current_level: 80,
    }),
    makeRosterChar({
      key: "arlecchino",
      name: "Arlecchino",
      element: "Pyro",
      owned: false,
      current_level: 1,
      specialty_name: "Rainbow Rose",
      talent_series: "Order",
    }),
    makeRosterChar({
      key: "nahida",
      name: "Nahida",
      element: "Dendro",
      owned: true,
      current_level: 70,
      specialty_name: "Kalpalata Lotus",
      talent_series: "Ingenuity",
    }),
  ];

  it("filters by owned vs prefarm mode, element pill, and search text", () => {
    expect(
      filterRosterCharacters(roster, { mode: "owned" }).map((c) => c.key)
    ).toEqual(["furina", "nahida"]);

    expect(
      filterRosterCharacters(roster, { mode: "prefarm" }).map((c) => c.key)
    ).toEqual(["furina", "arlecchino", "nahida"]);

    expect(
      filterRosterCharacters(roster, {
        mode: "prefarm",
        element: "Pyro",
      }).map((c) => c.key)
    ).toEqual(["arlecchino"]);

    expect(
      filterRosterCharacters(roster, {
        mode: "owned",
        search: "kalpalata",
      }).map((c) => c.key)
    ).toEqual(["nahida"]);
  });

  it("initializes owned vs pre-farm build drafts with exact spec defaults", () => {
    const ownedDraft = createBuildDraftFromCharacter(roster[0], "owned");
    expect(ownedDraft).toEqual({
      character_key: "furina",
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
    });

    const prefarmDraft = createBuildDraftFromCharacter(roster[1], "prefarm");
    expect(prefarmDraft).toEqual({
      character_key: "arlecchino",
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
    });
  });

  it("handles 80 vs 80+ ascension boundary flags and display formatting", () => {
    for (const lvl of [20, 40, 50, 60, 70, 80]) {
      expect(isAscensionBoundary(lvl)).toBe(true);
    }
    expect(isAscensionBoundary(79)).toBe(false);
    expect(isAscensionBoundary(81)).toBe(false);

    expect(formatLevelWithAscension(80, false)).toBe("80");
    expect(formatLevelWithAscension(80, true)).toBe("80+");
    expect(formatLevelWithAscension(85, true)).toBe("85");

    const req = toCalculateRequest({
      ...createBuildDraftFromCharacter(roster[0], "owned"),
      current_level: 81,
      current_ascended: true,
    });
    expect(req.current_ascended).toBe(false);
  });

  it("highlights open talent domains for active builds without matching completed builds", () => {
    const domains: DomainScheduleItem[] = [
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
    ];

    const activeBuild = makeBuild({ completed: false });
    const completedBuild = makeBuild({
      id: 2,
      character_name: "Clorinde",
      completed: true,
    });

    const targets = buildPlannerTargetsByDomainId(
      [],
      [activeBuild, completedBuild],
      domains
    );
    expect(targets.get("talent_fontaine_justice")).toEqual(["Furina"]);
  });
});

describe("M4 material overlay remaining count & auto-uncollect expiry", () => {
  it("computes remaining material count and overlay HUD banner summary", () => {
    const overlay = makeOverlay({
      material_name: "Lakelight Lily",
      remaining_count: 54,
      total_count: 78,
      collected_count: 24,
    });
    expect(getOverlayRemainingSummary(overlay)).toBe(
      "Farming: Lakelight Lily (54/78 remaining)"
    );
    expect(getRemainingMaterialCount({ required: 60, owned: 12 })).toBe(48);
    expect(getRemainingMaterialCount({ required: 60, owned: 80 })).toBe(0);
  });

  it("triggers auto-uncollect expiry key only when respawn_at <= nowMs", () => {
    const overlay = makeOverlay();
    const respawnMs = Date.parse("2026-12-11T00:00:00Z");

    expect(getExpiredOverlayNodeIds(overlay, respawnMs - 1)).toEqual([]);
    expect(getOverlayExpiryTriggerKey(overlay, respawnMs - 1)).toBeNull();

    expect(getExpiredOverlayNodeIds(overlay, respawnMs)).toEqual(["node_1"]);
    expect(getOverlayExpiryTriggerKey(overlay, respawnMs)).toBe(
      "lakelight_lily:node_1"
    );

    // Same expired set produces identical key so ref guard fires once per expired node set
    expect(getOverlayExpiryTriggerKey(overlay, respawnMs + 5000)).toBe(
      "lakelight_lily:node_1"
    );
  });

  it("refreshes material overlay sequentially BEFORE fetching timers on expiry", async () => {
    const events: string[] = [];
    let overlayResolved = false;

    const refreshOverlay = vi.fn(async () => {
      events.push("refreshOverlay:start");
      await Promise.resolve();
      overlayResolved = true;
      events.push("refreshOverlay:end");
      return makeOverlay({ collected_count: 0, remaining_count: 3 });
    });

    const fetchTimers = vi.fn(async (): Promise<TimerResponse[]> => {
      expect(overlayResolved).toBe(true);
      events.push("fetchTimers");
      return [];
    });

    const result = await refreshOverlayThenTimers(
      "lakelight_lily",
      refreshOverlay,
      fetchTimers
    );

    expect(events).toEqual([
      "refreshOverlay:start",
      "refreshOverlay:end",
      "fetchTimers",
    ]);
    expect(result.overlay?.remaining_count).toBe(3);
    expect(result.timers).toEqual([]);

    // Does not fetch timers if overlay refresh returns null (failed)
    const fetchTimersSkipped = vi.fn(async () => []);
    const failRes = await refreshOverlayThenTimers(
      "lakelight_lily",
      async () => null,
      fetchTimersSkipped
    );
    expect(failRes).toEqual({ overlay: null, timers: null });
    expect(fetchTimersSkipped).not.toHaveBeenCalled();
  });
});

describe("M4 grouped timer display helpers", () => {
  it("shows grouped node badge for material-linked or multi-node timers only", () => {
    const groupedSpecialty: TimerResponse = {
      id: 1,
      label: "Lakelight Lily",
      category: "local_specialty",
      duration_seconds: 172800,
      started_at: "2026-12-09T00:00:00Z",
      expires_at: "2026-12-11T00:00:00Z",
      material_key: "lakelight_lily",
      harvested_count: 14,
    };

    const singleLinkedBoss: TimerResponse = {
      id: 2,
      label: "Hydro Tulpa (Water That Failed To Transcend)",
      category: "world_boss",
      duration_seconds: 180,
      started_at: "2026-12-09T00:00:00Z",
      expires_at: "2026-12-09T00:03:00Z",
      material_key: "water_that_failed_to_transcend",
      harvested_count: 1,
    };

    const manualTimer: TimerResponse = {
      id: 3,
      label: "Custom Boss Timer",
      category: "custom",
      duration_seconds: 180,
      started_at: "2026-12-09T00:00:00Z",
      expires_at: "2026-12-09T00:03:00Z",
      material_key: null,
      harvested_count: 1,
    };

    expect(isGroupedMaterialTimer(groupedSpecialty)).toBe(true);
    expect(formatGroupedNodeCount(groupedSpecialty.harvested_count)).toBe(
      "×14 nodes"
    );

    expect(isGroupedMaterialTimer(singleLinkedBoss)).toBe(true);
    expect(formatGroupedNodeCount(singleLinkedBoss.harvested_count)).toBe(
      "×1 nodes"
    );

    expect(isGroupedMaterialTimer(manualTimer)).toBe(false);
  });

  it("triggers grouped timer reconciliation when a grouped deadline passes even without an overlay", () => {
    const manualExpired: TimerResponse = {
      id: 1,
      label: "Manual Timer",
      category: "custom",
      duration_seconds: 180,
      started_at: "2026-12-09T00:00:00Z",
      expires_at: "2026-12-09T00:03:00Z",
      material_key: null,
      harvested_count: 1,
    };

    const groupedTwoNodes: TimerResponse = {
      id: 2,
      label: "Lakelight Lily",
      category: "local_specialty",
      duration_seconds: 172800,
      started_at: "2026-12-09T00:00:00Z",
      expires_at: "2026-12-11T00:00:00Z",
      material_key: "lakelight_lily",
      harvested_count: 2,
    };

    const beforeMs = Date.parse("2026-12-10T23:59:59Z");
    const afterFirstMs = Date.parse("2026-12-11T00:00:01Z");

    // Manual expired timer alone does not trigger grouped reconciliation
    expect(getGroupedTimerExpiryTriggerKey([manualExpired], afterFirstMs)).toBeNull();

    // Grouped timer before expiry does not trigger
    expect(
      getGroupedTimerExpiryTriggerKey([manualExpired, groupedTwoNodes], beforeMs)
    ).toBeNull();

    // Grouped timer after first node expires triggers reconciliation with deterministic key
    expect(
      getGroupedTimerExpiryTriggerKey([manualExpired, groupedTwoNodes], afterFirstMs)
    ).toBe("2:lakelight_lily:2026-12-11T00:00:00Z:2");

    // Once reconciled to remaining node with future deadline, trigger key clears
    const groupedOneNodeFuture: TimerResponse = {
      ...groupedTwoNodes,
      started_at: "2026-12-09T01:00:00Z",
      expires_at: "2026-12-11T01:00:00Z",
      harvested_count: 1,
    };
    expect(
      getGroupedTimerExpiryTriggerKey([groupedOneNodeFuture], afterFirstMs)
    ).toBeNull();
  });
});
