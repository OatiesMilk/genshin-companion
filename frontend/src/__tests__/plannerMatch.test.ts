import { describe, expect, it } from "vitest";
import { buildGoalsByDomainId, goalMatchesDomainSeries } from "../lib/plannerMatch";
import type { DomainScheduleItem, FarmingGoalResponse } from "../types/api";

const SUNDAY_FORSAKEN_RIFT: DomainScheduleItem[] = [
  {
    id: "talent_mondstadt_freedom",
    domain_name: "Forsaken Rift",
    region: "Mondstadt",
    category: "talent",
    series_name: "Freedom",
    materials: [
      "Teachings of Freedom",
      "Guide to Freedom",
      "Philosophies of Freedom",
    ],
    schedule_days: ["Monday", "Thursday", "Sunday"],
  },
  {
    id: "talent_mondstadt_resistance",
    domain_name: "Forsaken Rift",
    region: "Mondstadt",
    category: "talent",
    series_name: "Resistance",
    materials: [
      "Teachings of Resistance",
      "Guide to Resistance",
      "Philosophies of Resistance",
    ],
    schedule_days: ["Tuesday", "Friday", "Sunday"],
  },
  {
    id: "talent_mondstadt_ballad",
    domain_name: "Forsaken Rift",
    region: "Mondstadt",
    category: "talent",
    series_name: "Ballad",
    materials: [
      "Teachings of Ballad",
      "Guide to Ballad",
      "Philosophies of Ballad",
    ],
    schedule_days: ["Wednesday", "Saturday", "Sunday"],
  },
];

function makeGoal(overrides: Partial<FarmingGoalResponse>): FarmingGoalResponse {
  return {
    id: 1,
    goal_type: "character",
    target_name: "Bennett",
    material_name: "Philosophies of Resistance",
    domain_name: "Forsaken Rift",
    open_days: ["Tuesday", "Friday", "Sunday"],
    current_count: 0,
    target_count: 18,
    priority: 3,
    notes: "",
    completed: false,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    ...overrides,
  };
}

describe("goalMatchesDomainSeries & buildGoalsByDomainId", () => {
  it("matches only the specific reward series on Sunday multi-series domains", () => {
    const bennett = makeGoal({
      target_name: "Bennett",
      material_name: "Philosophies of Resistance",
      domain_name: "Forsaken Rift",
    });

    const mapped = buildGoalsByDomainId([bennett], SUNDAY_FORSAKEN_RIFT);
    expect(mapped.get("talent_mondstadt_resistance")).toEqual(["Bennett"]);
    expect(mapped.has("talent_mondstadt_freedom")).toBe(false);
    expect(mapped.has("talent_mondstadt_ballad")).toBe(false);
  });

  it("ignores completed goals and matches custom series strings", () => {
    const completedGoal = makeGoal({ completed: true });
    const customGoal = makeGoal({
      id: 2,
      target_name: "Fischl",
      material_name: "Ballad books",
    });

    expect(goalMatchesDomainSeries(completedGoal, SUNDAY_FORSAKEN_RIFT[1])).toBe(false);
    expect(goalMatchesDomainSeries(customGoal, SUNDAY_FORSAKEN_RIFT[2])).toBe(true);
    expect(goalMatchesDomainSeries(customGoal, SUNDAY_FORSAKEN_RIFT[0])).toBe(false);
  });
});
