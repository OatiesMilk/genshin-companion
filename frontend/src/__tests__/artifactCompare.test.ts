import { describe, expect, it } from "vitest";
import {
  compareArtifacts,
  getPlannerBuildCharacterNames,
  isCharacterInActiveBuilds,
} from "../lib/artifactCompare";
import type { CharacterBuildResponse, ScannedArtifact } from "../types/api";

function makeArtifact(
  id: number,
  overrides: Partial<ScannedArtifact> = {}
): ScannedArtifact {
  return {
    id,
    set: "Emblem of Severed Fate",
    set_key: "EmblemOfSeveredFate",
    slot: "flower",
    slot_label: "Flower of Life",
    rarity: 5,
    level: 20,
    main_stat: "HP",
    main_stat_key: "hp",
    main_stat_value: 4780,
    main_stat_is_percent: false,
    substats: [
      {
        key: "critRate_",
        label: "CRIT Rate",
        value: 10.5,
        is_percent: true,
        estimated_rolls: 3,
        roll_tier: "high",
        rv_percent: 270,
      },
      {
        key: "critDMG_",
        label: "CRIT DMG",
        value: 14.0,
        is_percent: true,
        estimated_rolls: 2,
        roll_tier: "mid",
        rv_percent: 180,
      },
    ],
    cv: 35.0,
    rv_percent: 450.0,
    projected_min_cv: 35.0,
    projected_max_cv: 35.0,
    projected_avg_cv: 35.0,
    projected_min_rv: 450.0,
    projected_max_rv: 450.0,
    top_characters: [],
    source_mode: "ocr",
    scanned_at: "2026-12-15T00:00:00Z",
    ...overrides,
  };
}

function makeBuild(
  characterName: string,
  completed = false
): Pick<CharacterBuildResponse, "character_name" | "completed"> {
  return {
    character_name: characterName,
    completed,
  };
}

describe("artifactCompare", () => {
  it("computes CV, RV, projected CV deltas and aligns matching + mismatched substats", () => {
    const baseline = makeArtifact(1, {
      cv: 30.0,
      rv_percent: 420.0,
      projected_avg_cv: 30.0,
      substats: [
        {
          key: "critRate_",
          label: "CRIT Rate",
          value: 7.0,
          is_percent: true,
          estimated_rolls: 2,
          roll_tier: "high",
          rv_percent: 180,
        },
        {
          key: "enerRech_",
          label: "Energy Recharge",
          value: 11.0,
          is_percent: true,
          estimated_rolls: 2,
          roll_tier: "mid",
          rv_percent: 170,
        },
      ],
    });

    const candidate = makeArtifact(2, {
      cv: 36.2,
      rv_percent: 500.0,
      projected_avg_cv: 36.2,
      substats: [
        {
          key: "critRate_",
          label: "CRIT Rate",
          value: 10.5,
          is_percent: true,
          estimated_rolls: 3,
          roll_tier: "high",
          rv_percent: 270,
        },
        {
          key: "atk_",
          label: "ATK%",
          value: 9.9,
          is_percent: true,
          estimated_rolls: 2,
          roll_tier: "mid",
          rv_percent: 170,
        },
      ],
    });

    const result = compareArtifacts(baseline, candidate);
    expect(result.sameSlot).toBe(true);
    expect(result.cvDelta).toBe(6.2);
    expect(result.rvDelta).toBe(80.0);
    expect(result.projectedAvgCvDelta).toBe(6.2);

    expect(result.substatRows.map((r) => r.key)).toEqual([
      "critRate_",
      "atk_",
      "enerRech_",
    ]);
    expect(result.substatRows[0].delta).toBe(3.5);
    expect(result.substatRows[1].baselineValue).toBeNull();
    expect(result.substatRows[1].candidateValue).toBe(9.9);
    expect(result.substatRows[1].delta).toBeNull();
    expect(result.substatRows[2].baselineValue).toBe(11.0);
    expect(result.substatRows[2].candidateValue).toBeNull();
    expect(result.substatRows[2].delta).toBeNull();
  });

  it("detects different slots", () => {
    const flower = makeArtifact(1, { slot: "flower" });
    const goblet = makeArtifact(2, { slot: "goblet" });
    expect(compareArtifacts(flower, goblet).sameSlot).toBe(false);
  });

  it("extracts active non-completed Planner builds and matches case-insensitively", () => {
    const names = getPlannerBuildCharacterNames([
      makeBuild("Mavuika", false),
      makeBuild("Hu Tao", true),
      makeBuild("  Citlali  ", false),
    ]);
    expect(isCharacterInActiveBuilds("mavuika", names)).toBe(true);
    expect(isCharacterInActiveBuilds("Citlali", names)).toBe(true);
    expect(isCharacterInActiveBuilds("Hu Tao", names)).toBe(false);
    expect(isCharacterInActiveBuilds("Bennett", names)).toBe(false);
  });
});
