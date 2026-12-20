// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ArtifactPanel } from "../components/ArtifactPanel";
import { useArtifacts } from "../hooks/useArtifacts";
import { api } from "../lib/api";
import * as good from "../lib/goodExport";
import { makeScannedArtifact } from "./artifactFixtures";

let container: HTMLDivElement;
let root: Root;
let state: ReturnType<typeof useArtifacts>;

const previous = makeScannedArtifact({
  slot: "flower",
  slot_label: "Flower of Life",
  main_stat: "HP",
  main_stat_key: "hp",
  main_stat_value: 4780,
  main_stat_is_percent: false,
});
const next = makeScannedArtifact({ id: 2, scanned_at: "2026-12-08T11:31:00Z" });
const detail = "Incomplete artifact OCR: +20 5-star artifact requires at least 4 substats (found 3)";

function Harness() {
  const artifacts = useArtifacts();
  state = artifacts;
  return (
    <ArtifactPanel
      {...artifacts}
      onSelectArtifact={artifacts.setSelectedId}
      onScanNow={artifacts.scanNow}
      onDeleteArtifact={artifacts.deleteItem}
      onClearHistory={artifacts.clearHistory}
      onExportGood={artifacts.exportGood}
    />
  );
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  vi.spyOn(api, "getArtifactConfig").mockResolvedValue({
    hotkey: "F9", hotkey_enabled: true, monitor_index: 1,
  });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function renderPanel(items = [previous]) {
  vi.spyOn(api, "getArtifactHistory").mockResolvedValue({
    items, total: items.length, limit: 50, offset: 0,
  });
  await act(async () => { root.render(<Harness />); });
}

async function click(label: string) {
  const button = Array.from(container.querySelectorAll("button")).find(
    (element) => element.textContent === label
  );
  expect(button).toBeDefined();
  await act(async () => { button!.click(); });
}

it.each(["F9", "Scan Now"])("marks the previous card after a failed %s until a successful scan", async (trigger) => {
  await renderPanel();
  if (trigger === "F9") {
    act(() => state.handleWsArtifactError(detail));
  } else {
    vi.spyOn(api, "scanArtifact").mockRejectedValueOnce(new Error(detail)).mockResolvedValueOnce(next);
    await click(trigger);
  }

  const alert = container.querySelector('[role="alert"]');
  expect(alert?.textContent).toContain("Scan failed. No new result.");
  expect(alert?.textContent).toContain(detail);
  expect(container.textContent).toContain("Previous scan");
  expect(container.querySelector("time")?.dateTime).toBe(previous.scanned_at);
  expect(state.artifacts).toEqual([previous]);

  if (trigger === "F9") {
    act(() => state.handleWsArtifact(next));
  } else {
    await click(trigger);
  }
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(container.textContent).not.toContain("Previous scan");
  expect(state.selectedArtifact).toEqual(next);
  expect(state.artifacts).toEqual([next, previous]);
});

it("does not suggest a previous result when the first scan fails", async () => {
  await renderPanel([]);
  act(() => state.handleWsArtifactError(detail));
  expect(container.querySelector('[role="alert"]')?.textContent).toContain(detail);
  expect(container.textContent).not.toContain("Previous scan");
});

it("does not describe a failed GOOD export as a failed scan", async () => {
  await renderPanel();
  vi.spyOn(api, "exportArtifactsGood").mockRejectedValue(new Error("Export failed"));
  await click("Export GOOD");
  expect(container.querySelector('[role="alert"]')?.textContent).toBe("Export failed");
  expect(container.textContent).not.toContain("Previous scan");
});

function deferred<T>() {
  let resolve!: (result: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

const latest = makeScannedArtifact({ id: 3, scanned_at: "2026-12-08T11:32:00Z" });

it("does not wait for slow config or replace a live scan when config arrives", async () => {
  const config = deferred<Awaited<ReturnType<typeof api.getArtifactConfig>>>();
  vi.mocked(api.getArtifactConfig).mockReturnValueOnce(config.promise);
  await renderPanel();
  expect(state.selectedArtifact).toEqual(previous);
  act(() => state.handleWsArtifact(next));
  await act(async () => config.resolve({ hotkey: "F8", hotkey_enabled: true, monitor_index: 1 }));
  expect(state.hotkeyLabel).toBe("F8");
  expect(state.artifacts).toEqual([next, previous]);
  expect(state.selectedArtifact).toEqual(next);
});

it("merges delayed history with scans, preserving selection and confirmed deletes", async () => {
  const history = deferred<Awaited<ReturnType<typeof api.getArtifactHistory>>>();
  vi.spyOn(api, "getArtifactHistory").mockReturnValueOnce(history.promise);
  await act(async () => { root.render(<Harness />); });
  act(() => state.handleWsArtifact(next));
  act(() => state.handleWsArtifact(latest));
  act(() => state.setSelectedId(next.id));
  vi.spyOn(api, "deleteArtifact").mockResolvedValue(undefined);
  await act(async () => { await state.deleteItem(latest.id); });
  act(() => state.handleWsArtifactError(detail));
  await act(async () => history.resolve({
    items: [latest, next, previous], total: 3, limit: 50, offset: 0,
  }));
  expect(state.artifacts).toEqual([next, previous]);
  expect(state.selectedArtifact).toEqual(next);
  expect(container.querySelector("time")?.dateTime).toBe(next.scanned_at);
  act(() => state.handleWsArtifact(latest));
  expect(state.artifacts).toEqual([next, previous]);
});

it("keeps a successful clear when a stale history snapshot arrives", async () => {
  await renderPanel();
  const history = deferred<Awaited<ReturnType<typeof api.getArtifactHistory>>>();
  vi.mocked(api.getArtifactHistory).mockReturnValueOnce(history.promise);
  act(() => { void state.loadHistory(); });
  vi.spyOn(api, "clearArtifactHistory").mockResolvedValue(undefined);
  await click("Clear");
  act(() => state.handleWsArtifact(next));
  await act(async () => history.resolve({
    items: [previous], total: 1, limit: 50, offset: 0,
  }));
  expect(state.artifacts).toEqual([next]);
});

it("does not erase a scan saved after clear when its HTTP response is delayed", async () => {
  await renderPanel();
  const cleared = deferred<number>();
  vi.spyOn(api, "clearArtifactHistory").mockReturnValueOnce(cleared.promise);
  vi.mocked(api.getArtifactHistory).mockResolvedValueOnce({
    items: [next], total: 1, limit: 50, offset: 0,
  });
  await click("Clear");
  act(() => state.handleWsArtifact(next));
  await act(async () => cleared.resolve(previous.id));
  expect(state.artifacts).toEqual([next]);
  expect(state.selectedArtifact).toEqual(next);
});

it.each([next.id, undefined])("ignores late HTTP after Clear and an empty refresh (cutoff %s)", async (cutoff) => {
  await renderPanel();
  const scan = deferred<typeof next>();
  const clear = deferred<number | undefined>();
  vi.spyOn(api, "scanArtifact").mockReturnValueOnce(scan.promise);
  vi.spyOn(api, "clearArtifactHistory").mockReturnValueOnce(clear.promise);
  vi.mocked(api.getArtifactHistory).mockResolvedValueOnce({
    items: [], total: 0, limit: 50, offset: 0,
  });

  await click("Scan Now");
  await click("Clear");
  act(() => state.handleWsArtifact(next));
  expect(state.artifacts).toEqual([next, previous]);
  await act(async () => clear.resolve(cutoff));
  expect(api.getArtifactHistory).toHaveBeenCalledTimes(2);
  expect(state.artifacts).toEqual([]);

  await act(async () => scan.resolve(next));
  expect(state.artifacts).toEqual([]);
  expect(state.selectedArtifact).toBeNull();
  expect(container.textContent).toContain("Scan history is empty.");
  expect(container.textContent).toContain("No Scanned Artifacts Yet");

  act(() => state.handleWsArtifact(latest));
  expect(state.artifacts).toEqual([latest]);
  expect(state.selectedArtifact).toEqual(latest);
});

it("keeps a new scan when a duplicate WebSocket event arrives during the Clear refresh", async () => {
  await renderPanel();
  const clear = deferred<number>();
  const history = deferred<Awaited<ReturnType<typeof api.getArtifactHistory>>>();
  vi.spyOn(api, "clearArtifactHistory").mockReturnValueOnce(clear.promise);
  vi.mocked(api.getArtifactHistory).mockReturnValueOnce(history.promise);
  const scan = deferred<typeof next>();
  vi.spyOn(api, "scanArtifact").mockReturnValueOnce(scan.promise);
  await click("Scan Now");
  await click("Clear");
  await act(async () => scan.resolve(next));
  await act(async () => clear.resolve(next.id));
  act(() => state.handleWsArtifact(next));
  act(() => state.handleWsArtifact(latest));
  await act(async () => history.resolve({ items: [], total: 0, limit: 50, offset: 0 }));
  expect(state.artifacts).toEqual([latest]);
  expect(state.selectedArtifact).toEqual(latest);
});

it("ignores both deliveries of a deleted scan even when neither arrived before Clear completed", async () => {
  await renderPanel();
  const scan = deferred<typeof next>();
  vi.spyOn(api, "scanArtifact").mockReturnValueOnce(scan.promise);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, {
    status: 204, headers: { "X-Artifact-Cleared-Through": String(next.id) },
  })));

  await click("Scan Now");
  await click("Clear");
  expect(state.artifacts).toEqual([]);
  act(() => state.handleWsArtifact(next));
  expect(state.selectedArtifact).toBeNull();
  act(() => state.handleWsArtifact(latest));
  await act(async () => scan.resolve(next));
  expect(state.artifacts).toEqual([latest]);
  expect(state.selectedArtifact).toEqual(latest);
});

it.each(["new scan", "selection", "failure"])(
  "ignores duplicate HTTP delivery after a newer %s",
  async (event) => {
    await renderPanel();
    const response = deferred<typeof next>();
    vi.spyOn(api, "scanArtifact").mockReturnValueOnce(response.promise);
    await click("Scan Now");
    act(() => state.handleWsArtifact(next));
    act(() => state.handleWsArtifact(latest));
    if (event === "selection") act(() => state.setSelectedId(previous.id));
    if (event === "failure") act(() => state.handleWsArtifactError(detail));
    await act(async () => response.resolve(next));
    expect(state.artifacts).toEqual([latest, next, previous]);
    expect(state.selectedArtifact).toEqual(event === "selection" ? previous : latest);
    expect(Boolean(container.querySelector("time"))).toBe(event === "failure");
  }
);

it("keeps scan status through exports, selection and a pending retry", async () => {
  await renderPanel([next, previous]);
  act(() => state.handleWsArtifactError(detail));
  const download = vi.spyOn(good, "downloadGoodJson").mockImplementation(() => {});
  vi.spyOn(api, "exportArtifactsGood")
    .mockRejectedValueOnce(new Error("Export failed"))
    .mockResolvedValueOnce({ format: "GOOD", version: 2, source: "Genshin Companion", artifacts: [] });
  await click("Export GOOD");
  expect(container.textContent).toContain("Export failed");
  expect(container.textContent).toContain("Scan failed. No new result.");
  await click("Export GOOD");
  expect(download).toHaveBeenCalledTimes(1);
  expect(container.textContent).not.toContain("Export failed");
  expect(container.querySelector("time")?.dateTime).toBe(next.scanned_at);
  act(() => state.setSelectedId(previous.id));
  const response = deferred<typeof next>();
  vi.spyOn(api, "scanArtifact").mockReturnValueOnce(response.promise);
  await click("Scan Now");
  expect(container.querySelector("time")?.dateTime).toBe(previous.scanned_at);
  expect(container.textContent).toContain(detail);
  await act(async () => response.resolve(latest));
  expect(container.querySelector("time")).toBeNull();
  expect(container.querySelector('[role="alert"]')).toBeNull();
  expect(state.selectedArtifact).toEqual(latest);
});

it.each(["delete", "clear"])("only unpins after a confirmed %s", async (action) => {
  await renderPanel([next, previous]);
  await click("Pin to Compare");
  act(() => state.setSelectedId(previous.id));
  expect(container.textContent).toContain("Clear Compare");
  const method = action === "delete" ? "deleteArtifact" : "clearArtifactHistory";
  vi.spyOn(api, method).mockRejectedValueOnce(new Error("Write failed")).mockResolvedValue(undefined);
  const submit = async () => {
    if (action === "clear") return click("Clear");
    await act(async () => {
      container.querySelector<HTMLButtonElement>('button[aria-label^="Delete scanned"]')!.click();
    });
  };
  await submit();
  expect(state.artifacts).toEqual([next, previous]);
  expect(container.textContent).toContain("Write failed");
  expect(container.textContent).toContain("Clear Compare");
  await submit();
  expect(state.artifacts).toEqual(action === "delete" ? [previous] : []);
  expect(container.textContent).not.toContain("Clear Compare");
  expect(container.textContent).not.toContain("Write failed");
});
