// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PlannerPanel } from "../components/PlannerPanel";
import type {
  PlannerTodayResponse,
  WeaponBuildResponse,
} from "../types/api";

function makeToday(): PlannerTodayResponse {
  return {
    server_timezone: "UTC+8",
    server_time: "2026-12-17T12:00:00+08:00",
    server_day: "Thursday",
    is_sunday_all_open: false,
    next_daily_reset_at: "2026-12-18T04:00:00+08:00",
    next_weekly_reset_at: "2026-12-21T04:00:00+08:00",
    daily_reset_in_seconds: 57600,
    weekly_reset_in_seconds: 403200,
    open_domains: [],
    active_goals: [],
  };
}

function makeWeaponBuildWithMora(owned = 50_000): WeaponBuildResponse {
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
    open_today: false,
    core_materials: [
      {
        key: "dross_of_pure_sacred_dewdrop",
        name: "Dross of Pure Sacred Dewdrop",
        category: "weapon_domain_t2",
        tier: "core",
        required: 5,
        owned: 0,
        map_material_key: null,
      },
    ],
    extra_materials: [
      {
        key: "mora",
        name: "Mora",
        category: "mora",
        tier: "extra",
        required: 1_131_445,
        owned,
        map_material_key: null,
      },
    ],
    estimated_resin: 560,
    total_mora: 1_131_445,
    total_exp: 9_064_450,
    completed: false,
    created_at: "2026-12-17T00:00:00Z",
    updated_at: "2026-12-17T00:00:00Z",
  };
}

function setRangeValue(input: HTMLInputElement, value: string): void {
  const descriptor = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value"
  );
  descriptor?.set?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

describe("PlannerPanel Mora slider regression tests", () => {
  let container: HTMLDivElement;
  let root: Root | null = null;

  beforeEach(() => {
    (
      globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    ).IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.appendChild(container);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (root) {
      act(() => {
        root?.unmount();
      });
      root = null;
    }
    container.remove();
  });

  it("keeps the Max button slot mounted when sliding Mora to max and commits once without snap-back flicker", async () => {
    let resolveUpdate: (() => void) | null = null;
    const onUpdateWeaponBuildMaterial = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveUpdate = resolve;
        })
    );

    root = createRoot(container);
    act(() => {
      root?.render(
        <PlannerPanel
          today={makeToday()}
          catalog={null}
          goals={[]}
          loading={false}
          onCreateGoal={async () => {}}
          onUpdateGoal={async () => {}}
          onDeleteGoal={async () => {}}
          builds={[]}
          weaponBuilds={[makeWeaponBuildWithMora(50_000)]}
          onUpdateWeaponBuildMaterial={onUpdateWeaponBuildMaterial}
        />
      );
    });

    // Open the weapon extras drawer so Mora row is rendered
    const drawerBtn = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Elite Drops, Common Drops, Ore & Mora")
    );
    expect(drawerBtn).toBeTruthy();
    act(() => {
      drawerBtn?.click();
    });

    const slider = container.querySelector(
      'input[type="range"][aria-label="Mora progress slider"]'
    ) as HTMLInputElement | null;
    expect(slider).not.toBeNull();
    expect(slider?.max).toBe("1140000");

    const maxBtn = container.querySelector(
      'button[title="Set Mora to 1,131,445"]'
    ) as HTMLButtonElement | null;
    expect(maxBtn).not.toBeNull();
    expect(maxBtn?.disabled).toBe(false);
    expect(maxBtn?.className).not.toContain("invisible");

    // Drag slowly past required up to sliderMax (1,140,000)
    act(() => {
      setRangeValue(slider!, "1140000");
    });

    // Clamped display shows 1,131,445/1,131,445 and Max button stays mounted (invisible + disabled) so slider never shifts width
    expect(container.textContent).toContain("1,131,445/1,131,445");
    const maxBtnWhileMaxed = container.querySelector(
      'button[title="Set Mora to 1,131,445"]'
    ) as HTMLButtonElement | null;
    expect(maxBtnWhileMaxed).toBe(maxBtn);
    expect(maxBtnWhileMaxed?.disabled).toBe(true);
    expect(maxBtnWhileMaxed?.className).toContain("invisible");
    expect(maxBtnWhileMaxed?.parentElement?.childElementCount).toBe(2);

    // Release slider: pointerup + mouseup must fire the update exactly once with 1,131,445
    act(() => {
      slider!.dispatchEvent(new Event("pointerup", { bubbles: true }));
      slider!.dispatchEvent(new Event("mouseup", { bubbles: true }));
    });
    expect(onUpdateWeaponBuildMaterial).toHaveBeenCalledTimes(1);
    expect(onUpdateWeaponBuildMaterial).toHaveBeenCalledWith(
      1,
      "mora",
      1_131_445
    );

    // While PATCH is still in-flight, displayOwned stays 1,131,445 (no snap-back flicker to 50,000)
    expect(container.textContent).toContain("1,131,445/1,131,445");

    // Parent updates build prop and resolves promise
    await act(async () => {
      root?.render(
        <PlannerPanel
          today={makeToday()}
          catalog={null}
          goals={[]}
          loading={false}
          onCreateGoal={async () => {}}
          onUpdateGoal={async () => {}}
          onDeleteGoal={async () => {}}
          builds={[]}
          weaponBuilds={[makeWeaponBuildWithMora(1_131_445)]}
          onUpdateWeaponBuildMaterial={onUpdateWeaponBuildMaterial}
        />
      );
      resolveUpdate?.();
    });

    expect(container.textContent).toContain("1,131,445/1,131,445");
  });
});
