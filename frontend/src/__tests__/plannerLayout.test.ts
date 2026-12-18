import { describe, expect, it } from "vitest";
import { movePlannerCard, orderPlannerCards } from "../lib/plannerLayout";

describe("Planner card order", () => {
  const keys = ["char:1", "goal:1", "char:2", "weapon:1", "char:3"];

  it("uses server order by default, skips removed IDs and appends new cards", () => {
    const cards = keys.map((key) => ({ key }));
    expect(orderPlannerCards(cards, [])).toEqual(cards);
    const saved = ["weapon:1", "char:42", "goal:1"];
    expect(orderPlannerCards(cards, saved).map((item) => item.key)).toEqual([
      "weapon:1", "goal:1", "char:1", "char:2", "char:3",
    ]);
    expect(cards.map((item) => item.key)).toEqual(keys);
  });

  it("inserts into the destination slot in either direction, preserving hidden slots", () => {
    const chars = ["char:1", "char:2", "char:3"];
    const moved = movePlannerCard(keys, chars, "char:1", "char:3");
    expect(moved).toEqual(["char:2", "goal:1", "char:3", "weapon:1", "char:1"]);
    expect(movePlannerCard(moved, ["char:2", "char:3", "char:1"], "char:1", "char:2")).toEqual(keys);
    expect(movePlannerCard(keys, chars, "goal:1", "char:2")).toEqual(keys);
    expect(movePlannerCard(keys, chars, "char:1", "char:4")).toEqual(keys);
  });
});
