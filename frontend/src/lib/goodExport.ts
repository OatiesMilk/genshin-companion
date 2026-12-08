import type {
  GoodArtifact,
  GoodExportResponse,
  ScannedArtifact,
} from "../types/api";

export function buildGoodFilename(now: Date = new Date()): string {
  const year = now.getUTCFullYear();
  const month = String(now.getUTCMonth() + 1).padStart(2, "0");
  const day = String(now.getUTCDate()).padStart(2, "0");
  return `genshin-companion-artifacts-${year}-${month}-${day}.good.json`;
}

export function toGoodArtifact(item: ScannedArtifact): GoodArtifact {
  return {
    setKey: item.set_key,
    slotKey: item.slot,
    level: item.level,
    rarity: item.rarity,
    mainStatKey: item.main_stat_key,
    location: "",
    lock: false,
    substats: item.substats.map((sub) => ({
      key: sub.key,
      value: sub.value,
    })),
  };
}

export function downloadGoodJson(
  data: GoodExportResponse,
  filename: string = buildGoodFilename()
): void {
  const json = JSON.stringify(data, null, 2);
  const blob = new Blob([json], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}
