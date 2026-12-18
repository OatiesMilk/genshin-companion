// @vitest-environment jsdom
import { act, type ComponentProps } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PlannerPanel } from "../components/PlannerPanel";
import { makeCharacterBuild, makeToday, makeWeaponBuild } from "./plannerFixtures";

describe("Planner card priorities and collapse", () => {
  let root: Root;
  let container: HTMLDivElement;
  const props: ComponentProps<typeof PlannerPanel> = {
    today: makeToday(),
    catalog: null,
    loading: false,
    builds: [makeCharacterBuild(), makeCharacterBuild({ id: 2, character_name: "Anastasya" })],
    weaponBuilds: [makeWeaponBuild()],
    goals: [{
      id: 1,
      target_name: "Bennett",
      goal_type: "character",
      material_name: "Guide to Resistance",
      domain_name: "Forsaken Rift",
      open_days: ["Tuesday", "Friday", "Sunday"],
      current_count: 4,
      target_count: 10,
      completed: false,
      priority: 3,
      notes: "Finish this week",
      created_at: "2026-12-09T00:00:00Z",
      updated_at: "2026-12-09T00:00:00Z",
    }],
    onCreateGoal: vi.fn(),
    onUpdateGoal: vi.fn(),
    onDeleteGoal: vi.fn(),
    onUpdateBuild: vi.fn(),
    onUpdateWeaponBuild: vi.fn(),
    onUpdateWeaponBuildMaterial: vi.fn(),
  };

  function render(overrides: Partial<typeof props> = {}) {
    act(() => root.render(<PlannerPanel {...props} {...overrides} />));
  }

  function remount() {
    act(() => root.unmount());
    root = createRoot(container);
    render({ builds: [], weaponBuilds: [], goals: [], loading: true });
    render();
  }

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    vi.restoreAllMocks();
    vi.clearAllMocks();
    localStorage.clear();
  });

  function card(key: string) {
    return container.querySelector<HTMLElement>(`[data-build-card="${key}"]`)!;
  }

  function order() {
    return Array.from(container.querySelectorAll<HTMLElement>("[data-build-card]"),
      (node) => node.dataset.buildCard);
  }

  function click(selector: string, parent: HTMLElement = container) {
    act(() => parent.querySelector<HTMLButtonElement>(selector)!.click());
  }

  function drag(source: string, target: string) {
    const dataTransfer = { setData: vi.fn() };
    function dispatch(node: Element, type: string) {
      const event = new Event(type, { bubbles: true, cancelable: true });
      Object.assign(event, { dataTransfer });
      act(() => { node.dispatchEvent(event); });
      return event;
    }
    const handle = card(source).querySelector('[draggable="true"]')!;
    dispatch(handle, "dragstart");
    expect(dispatch(card(target), "dragover").defaultPrevented).toBe(true);
    dispatch(card(target), "drop");
    dispatch(handle, "dragend");
  }

  it("persists mixed priorities through loading, refresh and filtered reorder without updating goals", () => {
    render();
    expect(order()).toEqual(["char:1", "char:2", "weapon:1", "goal:1"]);
    drag("weapon:1", "char:2");
    drag("goal:1", "char:1");
    expect(order()).toEqual(["goal:1", "char:1", "weapon:1", "char:2"]);
    click('[role="tab"]:nth-child(2)');
    expect(order()).toEqual(["char:1", "char:2"]);
    drag("char:1", "char:2");
    click('[role="tab"]:first-child');
    expect(order()).toEqual(["goal:1", "char:2", "weapon:1", "char:1"]);
    remount();
    expect(order()).toEqual(["goal:1", "char:2", "weapon:1", "char:1"]);
    expect(props.onUpdateGoal).not.toHaveBeenCalled();
    expect(props.onUpdateBuild).not.toHaveBeenCalled();
    expect(props.onUpdateWeaponBuild).not.toHaveBeenCalled();
    expect(props.onUpdateWeaponBuildMaterial).not.toHaveBeenCalled();
  });

  it("keeps summaries and completion independent, restores extras, sliders and goal controls", () => {
    render();
    const weapon = card("weapon:1");
    click('button[aria-expanded="false"]', weapon);
    expect(weapon.textContent).toContain("Drop of Tainted Water");
    click('[aria-label^="Collapse"]', weapon);
    expect(weapon.textContent).not.toContain("Drop of Tainted Water");
    expect(weapon.querySelector('input[type="range"]')).toBeNull();
    expect(weapon.textContent).toContain("Lv 1 → 90");
    expect(weapon.textContent).toContain("Resin");
    expect(card("char:1").textContent).toContain("Lakelight Lily");
    click('[aria-label^="Expand"]', weapon);
    expect(weapon.textContent).toContain("Drop of Tainted Water");
    expect(weapon.querySelector('input[type="range"]')).not.toBeNull();

    for (const key of ["weapon:1", "char:1", "goal:1"]) {
      click('[aria-label^="Collapse"]', card(key));
      expect(card(key).textContent).toContain("Open Today");
      expect(card(key).querySelector('[aria-label^="Expand"]')?.getAttribute("aria-expanded")).toBe("false");
    }
    drag("char:1", "goal:1");
    remount();
    expect(card("char:1").textContent).toContain("Lv 80 → 90");
    expect(card("char:1").textContent).toContain("0/2 materials ready");
    expect(card("char:2").textContent).toContain("Lakelight Lily");
    expect(card("weapon:1").querySelector('input[type="range"]')).toBeNull();
    const goal = card("goal:1");
    expect(goal.textContent).toContain("4/10");
    expect(goal.textContent).toContain("P3");
    expect(goal.textContent).not.toContain("Finish this week");
    expect(goal.querySelector('[aria-label="Increment goal count"]')).toBeNull();
    click('[aria-label^="Expand"]', goal);
    expect(goal.textContent).toContain("Finish this week");
    expect(goal.querySelector('[aria-label="Increment goal count"]')).not.toBeNull();
    render({ builds: [makeCharacterBuild({ completed: true })] });
    expect(card("char:1").querySelector('[aria-pressed="true"]')).not.toBeNull();
    expect(card("char:1").textContent).not.toContain("Open Today");
  });

  it("supports keyboard priority moves and falls back to in-memory state on storage errors", () => {
    vi.spyOn(Storage.prototype, "getItem").mockReturnValue("bad-json");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    render();
    const handle = card("char:2").querySelector('[draggable="true"]')!;
    act(() => {
      handle.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true }));
    });
    expect(order()[0]).toBe("char:2");
    expect(container.textContent).toContain("Browser storage unavailable");
    click('[aria-label^="Collapse"]', card("char:2"));
    expect(card("char:2").textContent).not.toContain("Lakelight Lily");
  });

  it("only counts required material tiers in a partial weapon build", () => {
    const weapon = makeWeaponBuild();
    weapon.core_materials[0].owned = weapon.core_materials[0].required;
    weapon.core_materials[3].required = 0;
    render({ weaponBuilds: [weapon] });
    click('[aria-label^="Collapse"]', card("weapon:1"));
    expect(card("weapon:1").textContent).toContain("1/6 materials ready");
  });

  it("routes actions by type and ID after a move, including on collapsed builds", async () => {
    const deleteWeapon = vi.fn(async () => {});
    render({ onDeleteWeaponBuild: deleteWeapon });
    drag("weapon:1", "char:1");
    click('[aria-label^="Collapse"]', card("weapon:1"));
    await act(async () => {
      card("weapon:1").querySelector<HTMLButtonElement>('[title="Mark completed"]')!.click();
      card("goal:1").querySelector<HTMLButtonElement>('[aria-label="Increment goal count"]')!.click();
    });
    expect(props.onUpdateWeaponBuild).toHaveBeenCalledWith(1, { completed: true });
    expect(props.onUpdateBuild).not.toHaveBeenCalled();
    expect(props.onUpdateGoal).toHaveBeenCalledWith(1, { current_count: 5 });
    await act(async () => {
      card("weapon:1").querySelector<HTMLButtonElement>('[aria-label^="Delete"]')!.click();
    });
    expect(deleteWeapon).toHaveBeenCalledWith(1);
    expect(props.onDeleteGoal).not.toHaveBeenCalled();
  });
});
