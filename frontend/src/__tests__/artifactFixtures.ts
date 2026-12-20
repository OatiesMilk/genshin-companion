import type { ScannedArtifact } from "../types/api";

export function makeScannedArtifact(
  overrides: Partial<ScannedArtifact> = {}
): ScannedArtifact {
  return {
    id: 1,
    set: "Emblem of Severed Fate",
    set_key: "EmblemOfSeveredFate",
    slot: "sands",
    slot_label: "Sands of Eon",
    rarity: 5,
    level: 20,
    main_stat: "Energy Recharge%",
    main_stat_key: "enerRech_",
    main_stat_value: 51.8,
    main_stat_is_percent: true,
    substats: [
      {
        key: "critRate_",
        label: "CRIT Rate",
        value: 10.5,
        is_percent: true,
        rv_percent: 269.9,
        estimated_rolls: 3,
        roll_tier: "high",
      },
      {
        key: "critDMG_",
        label: "CRIT DMG",
        value: 21.0,
        is_percent: true,
        rv_percent: 270.3,
        estimated_rolls: 3,
        roll_tier: "high",
      },
      {
        key: "hp",
        label: "HP",
        value: 1046,
        is_percent: false,
        rv_percent: 350.1,
        estimated_rolls: 4,
        roll_tier: "high",
      },
      {
        key: "atk_",
        label: "ATK%",
        value: 5.3,
        is_percent: true,
        rv_percent: 90.9,
        estimated_rolls: 1,
        roll_tier: "high",
      },
    ],
    cv: 42.0,
    rv_percent: 981.2,
    projected_min_cv: 42.0,
    projected_max_cv: 42.0,
    projected_avg_cv: 42.0,
    projected_min_rv: 981.2,
    projected_max_rv: 981.2,
    top_characters: [
      {
        name: "Raiden Shogun",
        element: "Electro",
        score: 94.5,
        reasons: ["4pc Set Match", "Preferred Sands (ER%)", "High Crit & ER"],
      },
    ],
    source_mode: "ocr",
    scanned_at: "2026-12-08T11:30:00Z",
    ...overrides,
  };
}
