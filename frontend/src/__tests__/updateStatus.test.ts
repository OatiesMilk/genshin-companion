import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import {
  formatDownloadProgress,
  isDirectAutoUpdateAvailable,
  isRestartedBackend,
  isUpdatePollActive,
  startUpdateRestartWatcher,
} from "../lib/updater";
import type {
  UpdateCheckResponse,
  UpdateInstallStatusResponse,
} from "../types/api";

const baseUpdate: UpdateCheckResponse = {
  current_version: "0.4.1",
  latest_version: "0.5.0",
  update_available: true,
  status: "update_available",
  release_url: "https://github.com/OatiesMilk/genshin-companion/releases/tag/v0.5.0",
  download_url:
    "https://github.com/OatiesMilk/genshin-companion/releases/download/v0.5.0/GenshinCompanion-Setup-0.5.0.exe",
  asset_name: "GenshinCompanion-Setup-0.5.0.exe",
  published_at: "2026-12-16T00:00:00Z",
  checked_at: "2026-12-16T00:00:00Z",
  repo: "OatiesMilk/genshin-companion",
  message: "Update v0.5.0 is available.",
  can_auto_update: true,
  install_mode: "installed",
  checksum_available: true,
};

const idleStatus: UpdateInstallStatusResponse = {
  state: "idle",
  target_version: null,
  asset_name: null,
  downloaded_bytes: 0,
  total_bytes: null,
  progress_percent: null,
  message: null,
  can_auto_update: false,
  install_mode: "installed",
  server_instance_id: "new-instance-2",
};

describe("in-app updater helpers", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("enables direct auto-update only when available for installed mode", () => {
    expect(isDirectAutoUpdateAvailable(baseUpdate, idleStatus)).toBe(true);
    expect(
      isDirectAutoUpdateAvailable(
        { ...baseUpdate, can_auto_update: false, install_mode: "portable" },
        { ...idleStatus, install_mode: "portable" }
      )
    ).toBe(false);
    expect(
      isDirectAutoUpdateAvailable(
        { ...baseUpdate, update_available: false, status: "up_to_date" },
        idleStatus
      )
    ).toBe(false);
  });

  it("formats MB progress cleanly with or without known total size", () => {
    expect(formatDownloadProgress(0, null)).toBe("Starting download...");
    expect(
      formatDownloadProgress(25 * 1024 * 1024, 100 * 1024 * 1024)
    ).toBe("25.0 / 100.0 MB");
    expect(formatDownloadProgress(12 * 1024 * 1024, null)).toBe("12.0 MB");
  });

  it("polls only while downloading or verifying", () => {
    expect(isUpdatePollActive({ ...idleStatus, state: "downloading" })).toBe(true);
    expect(isUpdatePollActive({ ...idleStatus, state: "verifying" })).toBe(true);
    expect(isUpdatePollActive({ ...idleStatus, state: "ready" })).toBe(false);
    expect(isUpdatePollActive({ ...idleStatus, state: "installing" })).toBe(false);
    expect(isUpdatePollActive({ ...idleStatus, state: "error" })).toBe(false);
  });

  it("detects restarted backend after offline gap or window focus and reloads once", async () => {
    vi.useFakeTimers();
    let offline = true;
    const listeners = new Map<string, Set<EventListenerOrEventListenerObject>>();
    const focusTarget = {
      addEventListener: (type: string, cb: EventListenerOrEventListenerObject) => {
        if (!listeners.has(type)) listeners.set(type, new Set());
        listeners.get(type)!.add(cb);
      },
      removeEventListener: (type: string, cb: EventListenerOrEventListenerObject) => {
        listeners.get(type)?.delete(cb);
      },
    };

    const onRestarted = vi.fn();
    const onTimeout = vi.fn();
    const checkStatus = vi.fn(async () => {
      if (offline) throw new TypeError("Failed to fetch");
      return idleStatus;
    });

    const stop = startUpdateRestartWatcher({
      previousInstanceId: "old-instance-1",
      checkStatus,
      onRestarted,
      onTimeout,
      pollIntervalMs: 500,
      timeoutMs: 10_000,
      focusTarget,
    });

    await vi.advanceTimersByTimeAsync(1100);
    expect(checkStatus).toHaveBeenCalledTimes(2);
    expect(onRestarted).not.toHaveBeenCalled();

    // Backend restarts and tray launcher focuses the existing browser window
    offline = false;
    for (const cb of listeners.get("focus") ?? []) {
      if (typeof cb === "function") cb(new Event("focus"));
    }
    await Promise.resolve();
    await Promise.resolve();

    expect(onRestarted).toHaveBeenCalledTimes(1);
    expect(onTimeout).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(5000);
    expect(onRestarted).toHaveBeenCalledTimes(1);
    stop();
  });

  it("triggers bounded timeout recovery when install cancels and backend never restarts", async () => {
    vi.useFakeTimers();
    let fakeNow = 1000;
    const onRestarted = vi.fn();
    const onTimeout = vi.fn();

    const stop = startUpdateRestartWatcher({
      previousInstanceId: "old-instance-1",
      checkStatus: vi.fn(
        async (): Promise<UpdateInstallStatusResponse> => ({
          ...idleStatus,
          state: "installing",
          server_instance_id: "old-instance-1",
        })
      ),
      onRestarted,
      onTimeout,
      pollIntervalMs: 500,
      timeoutMs: 2000,
      now: () => fakeNow,
      focusTarget: null,
    });

    expect(
      isRestartedBackend(
        { ...idleStatus, state: "installing", server_instance_id: "old-instance-1" },
        "old-instance-1"
      )
    ).toBe(false);

    fakeNow += 500;
    await vi.advanceTimersByTimeAsync(500);
    expect(onTimeout).not.toHaveBeenCalled();

    fakeNow += 2000;
    await vi.advanceTimersByTimeAsync(500);
    expect(onTimeout).toHaveBeenCalledTimes(1);
    expect(onRestarted).not.toHaveBeenCalled();
    stop();
  });

  it("attaches custom X-Genshin-Companion-Action updater header on POST calls", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify(idleStatus), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.startAppUpdateDownload();
    await api.applyAppUpdate();

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [, firstInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const [, secondInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect((firstInit.headers as Record<string, string>)["X-Genshin-Companion-Action"]).toBe(
      "updater"
    );
    expect((secondInit.headers as Record<string, string>)["X-Genshin-Companion-Action"]).toBe(
      "updater"
    );
  });
});
