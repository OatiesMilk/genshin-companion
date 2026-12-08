import { afterEach, describe, expect, it, vi } from "vitest";
import { upsertScannedArtifact } from "../hooks/useArtifacts";
import {
  buildGoodFilename,
  downloadGoodJson,
  toGoodArtifact,
} from "../lib/goodExport";
import type {
  GoodExportResponse,
  ScannedArtifact,
  WsEnvelope,
} from "../types/api";

function makeScannedArtifact(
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

describe("goodExport helpers", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("builds a zero-padded UTC GOOD v2 filename", () => {
    const dt = new Date("2026-03-05T23:59:00Z");
    expect(buildGoodFilename(dt)).toBe(
      "genshin-companion-artifacts-2026-03-05.good.json"
    );
  });

  it("maps ScannedArtifact to strict GOOD v2 artifact format", () => {
    const scanned = makeScannedArtifact();
    const good = toGoodArtifact(scanned);

    expect(good).toEqual({
      setKey: "EmblemOfSeveredFate",
      slotKey: "sands",
      level: 20,
      rarity: 5,
      mainStatKey: "enerRech_",
      location: "",
      lock: false,
      substats: [
        { key: "critRate_", value: 10.5 },
        { key: "critDMG_", value: 21.0 },
        { key: "hp", value: 1046 },
        { key: "atk_", value: 5.3 },
      ],
    });
  });

  it("serializes GOOD v2 JSON and triggers a clean download + URL revoke", async () => {
    const scanned = makeScannedArtifact();
    const exportPayload: GoodExportResponse = {
      format: "GOOD",
      version: 2,
      source: "Genshin Companion",
      artifacts: [toGoodArtifact(scanned)],
    };

    let capturedBlob: Blob | null = null;
    const createObjectURL = vi.fn((blob: Blob) => {
      capturedBlob = blob;
      return "blob:genshin-companion-test";
    });
    const revokeObjectURL = vi.fn();

    const anchor = {
      href: "",
      download: "",
      click: vi.fn(),
    };
    const appendChild = vi.fn();
    const removeChild = vi.fn();

    vi.stubGlobal("URL", {
      createObjectURL,
      revokeObjectURL,
    });
    vi.stubGlobal("document", {
      createElement: vi.fn(() => anchor),
      body: {
        appendChild,
        removeChild,
      },
    });

    downloadGoodJson(exportPayload, "custom-export.good.json");

    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(anchor.href).toBe("blob:genshin-companion-test");
    expect(anchor.download).toBe("custom-export.good.json");
    expect(appendChild).toHaveBeenCalledWith(anchor);
    expect(anchor.click).toHaveBeenCalledTimes(1);
    expect(removeChild).toHaveBeenCalledWith(anchor);
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:genshin-companion-test");

    expect(capturedBlob).not.toBeNull();
    const parsed = JSON.parse(await capturedBlob!.text()) as GoodExportResponse;
    expect(parsed.format).toBe("GOOD");
    expect(parsed.version).toBe(2);
    expect(parsed.source).toBe("Genshin Companion");
    expect(parsed.artifacts).toHaveLength(1);
    expect(parsed.artifacts[0].setKey).toBe("EmblemOfSeveredFate");
  });
});

describe("artifact WebSocket state & dedupe logic", () => {
  it("prepends newly scanned artifacts and dedupes matching IDs", () => {
    const a1 = makeScannedArtifact({ id: 1, level: 16, cv: 28.0 });
    const a2 = makeScannedArtifact({
      id: 2,
      set: "Crimson Witch of Flames",
      set_key: "CrimsonWitchOfFlames",
      slot: "goblet",
    });

    const afterFirst = upsertScannedArtifact([], a1);
    expect(afterFirst.map((item) => item.id)).toEqual([1]);

    const afterSecond = upsertScannedArtifact(afterFirst, a2);
    expect(afterSecond.map((item) => item.id)).toEqual([2, 1]);

    // Re-receiving id=1 via WebSocket updates and moves it to front without duplicates
    const a1Updated = makeScannedArtifact({ id: 1, level: 20, cv: 42.0 });
    const afterDedupe = upsertScannedArtifact(afterSecond, a1Updated);
    expect(afterDedupe.map((item) => item.id)).toEqual([1, 2]);
    expect(afterDedupe[0].level).toBe(20);
    expect(afterDedupe[0].cv).toBe(42.0);
  });

  it("handles artifact_scanned and artifact_error envelopes distinctly from M1 error", () => {
    const scannedEnvelope: WsEnvelope = {
      type: "artifact_scanned",
      payload: makeScannedArtifact({ id: 10 }),
    };
    const artifactErrEnvelope: WsEnvelope = {
      type: "artifact_error",
      payload: { detail: "No artifact card detected on Monitor 1" },
    };
    const notesErrEnvelope: WsEnvelope = {
      type: "error",
      payload: { detail: "HoYoLAB cookies invalid" },
    };

    let artifacts: ScannedArtifact[] = [];
    let artifactError: string | null = null;
    let notesError: string | null = null;

    const dispatch = (msg: WsEnvelope) => {
      if (msg.type === "artifact_scanned") {
        artifacts = upsertScannedArtifact(artifacts, msg.payload);
        artifactError = null;
      } else if (msg.type === "artifact_error") {
        artifactError = msg.payload.detail;
      } else if (msg.type === "error") {
        notesError = msg.payload.detail;
      }
    };

    dispatch(artifactErrEnvelope);
    expect(artifactError).toBe("No artifact card detected on Monitor 1");
    expect(notesError).toBeNull();

    dispatch(notesErrEnvelope);
    expect(notesError).toBe("HoYoLAB cookies invalid");
    expect(artifactError).toBe("No artifact card detected on Monitor 1");

    dispatch(scannedEnvelope);
    expect(artifacts).toHaveLength(1);
    expect(artifacts[0].id).toBe(10);
    expect(artifactError).toBeNull();
  });
});

describe("CV / RV% / stat display formatting", () => {
  it("formats percent vs flat values and CV/RV badges consistently", () => {
    const formatStatValue = (value: number, isPercent: boolean): string => {
      if (isPercent) {
        return `${value.toFixed(1)}%`;
      }
      return Number.isInteger(value)
        ? value.toLocaleString("en-US")
        : value.toFixed(1);
    };

    const art = makeScannedArtifact();
    expect(formatStatValue(art.main_stat_value, art.main_stat_is_percent)).toBe(
      "51.8%"
    );
    expect(formatStatValue(1046, false)).toBe("1,046");
    expect(formatStatValue(4780, false)).toBe("4,780");
    expect(`CV ${art.cv.toFixed(1)}`).toBe("CV 42.0");
    expect(`RV ${art.rv_percent.toFixed(1)}%`).toBe("RV 981.2%");
    expect(
      `${art.projected_min_cv.toFixed(1)} – ${art.projected_max_cv.toFixed(1)}`
    ).toBe("42.0 – 42.0");
  });
});
