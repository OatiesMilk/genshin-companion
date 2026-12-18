// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ExplorationMap } from "../components/ExplorationMap";
import { SettingsModal } from "../components/SettingsModal";
import { Sidebar } from "../components/Sidebar";
import { useExplorationMap } from "../hooks/useExplorationMap";
import { useMapAssetsSync } from "../hooks/useMapAssetsSync";
import { api } from "../lib/api";
import { resetSettingsCoordinatorForTests } from "../lib/welcomeState";
import type {
  AppSettingsResponse,
  MapAssetsStatusResponse,
  MapConfigResponse,
  TrackerStatusResponse,
} from "../types/api";

vi.mock("leaflet", () => {
  const makeLayer = () => ({
    addTo: vi.fn().mockReturnThis(),
    remove: vi.fn(),
    clearLayers: vi.fn(),
    setZIndex: vi.fn().mockReturnThis(),
    setUrl: vi.fn().mockReturnThis(),
    setLatLng: vi.fn().mockReturnThis(),
    setOpacity: vi.fn().mockReturnThis(),
    on: vi.fn().mockReturnThis(),
    bindPopup: vi.fn().mockReturnThis(),
    openPopup: vi.fn().mockReturnThis(),
  });
  const makeBounds = () => ({
    getSouth: () => -256,
    getWest: () => -256,
    getNorth: () => 256,
    getEast: () => 256,
  });
  const makeMap = () => ({
    getBounds: vi.fn(makeBounds),
    getZoom: vi.fn(() => 2),
    on: vi.fn(),
    off: vi.fn(),
    remove: vi.fn(),
    invalidateSize: vi.fn(),
    setView: vi.fn(),
    setMaxZoom: vi.fn(),
    panTo: vi.fn(),
    fitBounds: vi.fn(),
    closePopup: vi.fn(),
    addLayer: vi.fn(),
    removeLayer: vi.fn(),
    hasLayer: vi.fn(() => false),
  });
  class MockGridLayer {
    addTo() {
      return this;
    }
    setZIndex() {
      return this;
    }
    remove() {}
    redraw() {}
    createTile() {
      return document.createElement("canvas");
    }
    static extend() {
      return MockGridLayer;
    }
  }
  return {
    default: {
      CRS: { Simple: {} },
      GridLayer: MockGridLayer,
      map: vi.fn(makeMap),
      layerGroup: vi.fn(makeLayer),
      canvas: vi.fn(() => ({})),
      popup: vi.fn(() => ({
        setContent: vi.fn().mockReturnThis(),
        setLatLng: vi.fn().mockReturnThis(),
        openOn: vi.fn().mockReturnThis(),
        isOpen: vi.fn(() => false),
        update: vi.fn(),
      })),
      imageOverlay: vi.fn(makeLayer),
      tileLayer: vi.fn(makeLayer),
      marker: vi.fn(makeLayer),
      divIcon: vi.fn(() => ({})),
      polyline: vi.fn(makeLayer),
      circleMarker: vi.fn(makeLayer),
    },
  };
});

function makeSettings(): AppSettingsResponse {
  return {
    mock_mode: false,
    server_region: "",
    artifact_hotkey: "F9",
    monitor_index: 1,
    genshin_uid: null,
    has_hoyolab_cookies: false,
    cookie_storage: "none",
  };
}

function makeMapConfig(): MapConfigResponse {
  return {
    map_key: "teyvat",
    name: "Teyvat",
    has_reference_map: true,
    reference_url: "/api/map/reference",
    tiles_url: "/api/map/tiles/{z}/{x}/{y}.png",
    max_zoom: 6,
    max_native_zoom: 6,
    world_min: -4096,
    world_max: 4096,
    map_scale: 1 / 16,
    underground_floors_count: 0,
  };
}

function makeTrackerStatus(): TrackerStatusResponse {
  return {
    running: false,
    mode: "live",
    hz: 1,
    confidence_threshold: 0.45,
    monitor_index: 1,
    active_map_key: "teyvat",
    last_position: null,
    last_error: null,
    started_at: null,
  };
}

function makeMapStatus(
  overrides: Partial<MapAssetsStatusResponse> = {}
): MapAssetsStatusResponse {
  return {
    state: "idle",
    local_version: "bd70cde160dbd523926208d9fa8961a1",
    latest_version: "new_ver_999",
    update_available: true,
    progress_percent: null,
    stage: "New HoYoLAB map data available.",
    last_checked_at: "2026-12-18T12:00:00Z",
    last_synced_at: null,
    error: null,
    ...overrides,
  };
}

function AppSyncHarness({
  initialCollapsed = false,
  initialSettingsOpen = false,
}: {
  initialCollapsed?: boolean;
  initialSettingsOpen?: boolean;
}) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(initialCollapsed);
  const [settingsOpen, setSettingsOpen] = useState(initialSettingsOpen);
  const explorationMap = useExplorationMap({ wsState: "offline" });
  const { mapAssetsStatus, updateMapAssetsStatus } = useMapAssetsSync({
    onSynced: () => {
      void explorationMap.refreshMapAssets();
    },
  });

  return (
    <div>
      <span data-testid="map-asset-revision">
        {explorationMap.mapAssetRevision}
      </span>
      <ExplorationMap
        sidebarCollapsed={sidebarCollapsed}
        wsState="offline"
        activeMapKey={explorationMap.activeMapKey}
        submaps={explorationMap.submaps}
        onSelectSubmap={explorationMap.selectSubmap}
        undergroundFloors={explorationMap.undergroundFloors}
        manualFloorOverride={explorationMap.manualFloorOverride}
        onManualFloorOverrideChange={explorationMap.setManualFloorOverride}
        detectedUnderground={explorationMap.detectedUnderground}
        effectiveFloorMode={explorationMap.effectiveFloorMode}
        selectedFloorId={explorationMap.selectedFloorId}
        onSelectedFloorIdChange={explorationMap.setSelectedFloorId}
        activeFloorId={explorationMap.activeFloorId}
        activeFloorName={explorationMap.activeFloorName}
        pins={explorationMap.pins}
        filteredPins={explorationMap.filteredPins}
        pinsLoading={explorationMap.pinsLoading}
        categoryFilter={explorationMap.categoryFilter}
        onCategoryFilterChange={explorationMap.setCategoryFilter}
        hideCollected={explorationMap.hideCollected}
        onHideCollectedChange={explorationMap.setHideCollected}
        searchQuery={explorationMap.searchQuery}
        onSearchQueryChange={explorationMap.setSearchQuery}
        onTrackerAction={explorationMap.trackerAction}
        trackerStatus={explorationMap.trackerStatus}
        mapConfig={explorationMap.mapConfig}
        mapAssetRevision={explorationMap.mapAssetRevision}
        mapUpdateAvailable={Boolean(mapAssetsStatus?.update_available)}
        onOpenSettings={() => setSettingsOpen(true)}
        trackerBusy={explorationMap.trackerBusy}
        playerPosition={explorationMap.playerPosition}
        autoFollow={explorationMap.autoFollow}
        onAutoFollowChange={explorationMap.setAutoFollow}
        error={explorationMap.error}
        onDismissError={explorationMap.dismissError}
        onToggleTracker={explorationMap.toggleTracker}
        onCreatePin={explorationMap.createPin}
        onUpdatePin={explorationMap.updatePin}
        onTogglePinCollected={explorationMap.togglePinCollected}
        onDeletePin={explorationMap.deletePin}
        nowMs={Date.now()}
        activeMaterialOverlay={explorationMap.activeMaterialOverlay}
        materialOverlayLoading={explorationMap.materialOverlayLoading}
        materialOverlayFocusSeq={explorationMap.materialOverlayFocusSeq}
        onClearMaterialOverlay={explorationMap.clearMaterialOverlay}
        onCollectMaterialNode={explorationMap.collectMaterialNode}
        onUncollectMaterialNode={explorationMap.uncollectMaterialNode}
      />
      <Sidebar
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        activeTab="daily"
        onTabChange={vi.fn()}
        theme="dark"
        onToggleTheme={vi.fn()}
        wsState="offline"
        notes={null}
        notesLoading={false}
        notesError={null}
        refreshingNotes={false}
        onRefreshNotes={vi.fn()}
        onSettingsLoaded={vi.fn()}
        onSettingsChanged={vi.fn()}
        today={null}
        catalog={null}
        goals={[]}
        plannerLoading={false}
        onCreateGoal={vi.fn()}
        onUpdateGoal={vi.fn()}
        onDeleteGoal={vi.fn()}
        roster={null}
        rosterLoading={false}
        onRefreshRoster={vi.fn()}
        builds={[]}
        onCalculateAscension={vi.fn()}
        onCreateBuild={vi.fn()}
        onUpdateBuild={vi.fn()}
        onUpdateBuildMaterial={vi.fn()}
        onDeleteBuild={vi.fn()}
        activeMaterialOverlay={explorationMap.activeMaterialOverlay}
        onShowMaterialOnMap={explorationMap.showMaterialOnMap}
        weaponRoster={null}
        weaponRosterLoading={false}
        onRefreshWeaponRoster={vi.fn()}
        weaponBuilds={[]}
        onCalculateWeaponAscension={vi.fn()}
        onCreateWeaponBuild={vi.fn()}
        onUpdateWeaponBuild={vi.fn()}
        onUpdateWeaponBuildMaterial={vi.fn()}
        onDeleteWeaponBuild={vi.fn()}
        timers={[]}
        presets={[]}
        onCreateTimer={vi.fn()}
        onDeleteTimer={vi.fn()}
        artifacts={[]}
        selectedArtifact={null}
        artifactsLoading={false}
        artifactScanning={false}
        artifactExporting={false}
        artifactError={null}
        artifactHotkeyLabel="F9"
        onSelectArtifact={vi.fn()}
        onScanArtifact={vi.fn()}
        onDeleteArtifact={vi.fn()}
        onClearArtifactHistory={vi.fn()}
        onExportArtifactsGood={vi.fn()}
        nowMs={Date.now()}
        settingsOpen={settingsOpen}
        onSettingsOpenChange={setSettingsOpen}
        mapAssetsStatus={mapAssetsStatus}
        onMapAssetsStatusChange={updateMapAssetsStatus}
      />
    </div>
  );
}

describe("Map Data Updates API & SettingsModal DOM tests", () => {
  let container: HTMLDivElement;
  let root: Root | null = null;

  function stubCommonHarnessApis() {
    vi.spyOn(api, "getSettings").mockResolvedValue(makeSettings());
    vi.spyOn(api, "checkAppUpdate").mockResolvedValue({
      current_version: "0.4.6",
      latest_version: null,
      update_available: false,
      status: "up_to_date",
      release_url: null,
      download_url: null,
      asset_name: null,
      published_at: null,
      checked_at: "2026-12-18T12:00:00Z",
      repo: "OatiesMilk/genshin-companion",
      message: null,
    });
    vi.spyOn(api, "getAppUpdateStatus").mockResolvedValue({
      state: "idle",
      target_version: null,
      asset_name: null,
      downloaded_bytes: 0,
      total_bytes: null,
      progress_percent: null,
      message: null,
      can_auto_update: false,
      install_mode: "dev",
    });
    vi.spyOn(api, "getMapPins").mockResolvedValue([]);
    vi.spyOn(api, "getMapConfig").mockResolvedValue(makeMapConfig());
    vi.spyOn(api, "getSubmaps").mockResolvedValue([]);
    vi.spyOn(api, "getUndergroundFloors").mockResolvedValue({
      map_key: "teyvat",
      total_count: 0,
      cached_image_count: 0,
      floors: [],
    });
    vi.spyOn(api, "getTrackerStatus").mockResolvedValue(makeTrackerStatus());
    return vi.spyOn(api, "getSubmapExplorationLayers").mockResolvedValue([]);
  }

  beforeEach(() => {
    (
      globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    ).IS_REACT_ACT_ENVIRONMENT = true;
    resetSettingsCoordinatorForTests();
    window.localStorage.clear();
    if (!globalThis.ResizeObserver) {
      globalThis.ResizeObserver = class {
        observe() {}
        unobserve() {}
        disconnect() {}
      };
    }
    container = document.createElement("div");
    document.body.appendChild(container);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    if (root) {
      act(() => {
        root?.unmount();
      });
      root = null;
    }
    container.remove();
  });

  it("shows the overlap pause and saves a distinct overlay hotkey", async () => {
    stubCommonHarnessApis();
    vi.spyOn(api, "getMapAssetsStatus").mockResolvedValue(makeMapStatus());
    const initial = { ...makeSettings(), overlay_available: true, overlay_enabled: false };
    vi.mocked(api.getSettings).mockResolvedValue(initial);
    vi.mocked(api.getTrackerStatus).mockResolvedValue({
      ...makeTrackerStatus(), running: true, paused_reason: "Paused — overlay overlaps minimap",
    });
    const save = vi.spyOn(api, "updateSettings").mockResolvedValue({
      ...initial, overlay_enabled: true, overlay_hotkey: "F8",
    });
    root = createRoot(container);
    await act(async () => root?.render(<AppSyncHarness initialSettingsOpen />));
    expect(container.textContent).toContain("Paused — overlay overlaps minimap");
    const key = container.querySelector<HTMLSelectElement>('[aria-label="Overlay hotkey"]')!;
    expect(key.value).toBe("F10");
    expect(key.querySelector<HTMLOptionElement>('option:disabled')?.textContent).toBe("F9");
    const fieldset = key.closest("fieldset")!;
    const opacity = fieldset.querySelector<HTMLInputElement>('input[type="range"]')!;
    expect([opacity.min, opacity.max]).toEqual(["75", "100"]);
    await act(async () => fieldset.querySelector<HTMLInputElement>('input[type="checkbox"]')?.click());
    await act(async () => {
      key.value = "F8";
      key.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await act(async () => key.form?.requestSubmit());
    expect(save).toHaveBeenCalledWith(expect.objectContaining({
      overlay_enabled: true, overlay_hotkey: "F8",
    }));
  });

  it("loads and saves the capture mode", async () => {
    stubCommonHarnessApis();
    vi.spyOn(api, "getMapAssetsStatus").mockResolvedValue(makeMapStatus());
    vi.mocked(api.getSettings).mockResolvedValue({ ...makeSettings(), hdr_mode: "off" });
    const save = vi.spyOn(api, "updateSettings").mockResolvedValue({ ...makeSettings(), hdr_mode: "on" });
    root = createRoot(container);
    await act(async () => root?.render(<AppSyncHarness initialSettingsOpen />));
    const select = container.querySelector<HTMLSelectElement>('[aria-label="HDR capture compensation"]')!;
    expect(select.value).toBe("off");
    await act(async () => {
      select.value = "on";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await act(async () => select.form?.requestSubmit());
    expect(save).toHaveBeenCalledWith(expect.objectContaining({ hdr_mode: "on" }));
    expect(select.value).toBe("on");
  });

  it("locks and unlocks the tracked cave and reports a full-map fix", async () => {
    stubCommonHarnessApis();
    vi.spyOn(api, "getMapAssetsStatus").mockResolvedValue(makeMapStatus());
    const status = { ...makeTrackerStatus(), running: true, last_position: {
      x: 1, y: 2, region: "teyvat", angle: 0, confidence: 1,
      active_floor_id: 8, is_underground: true,
    }};
    vi.mocked(api.getTrackerStatus).mockResolvedValue(status);
    const lock = vi.spyOn(api, "setFloorLock").mockImplementation(async id => ({
      ...status, locked_floor_id: id,
    }));
    vi.spyOn(api, "quickSync").mockResolvedValue(status);
    root = createRoot(container);
    await act(async () => root?.render(<AppSyncHarness />));
    const click = async (label: string) => {
      const button = Array.from(container.querySelectorAll("button")).find(b => b.textContent?.includes(label));
      expect(button, label).toBeTruthy();
      await act(async () => button?.click());
    };
    await click("Layers & Filters");
    await click("Lock selected floor");
    expect(lock).toHaveBeenCalledWith(8);
    await click("Unlock floor");
    expect(lock).toHaveBeenLastCalledWith(null);
    await click("Sync M");
    expect(container.textContent).toContain("Synced");
  });

  it("calls /api/map/assets/status and /api/map/assets/sync with expected methods and headers", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify(makeMapStatus()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.getMapAssetsStatus(true);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/map/assets/status?force=true",
      expect.objectContaining({
        headers: expect.objectContaining({
          "Content-Type": "application/json",
        }),
      })
    );

    await api.syncMapAssets();
    const [, syncInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(fetchMock.mock.calls[1][0]).toBe("/api/map/assets/sync");
    expect(syncInit.method).toBe("POST");
    expect(syncInit.headers).toMatchObject({
      "Content-Type": "application/json",
      "X-Genshin-Companion-Action": "api",
    });
  });

  it("shows update badge in SettingsModal, triggers sync, polls to completion, and notifies parent", async () => {
    vi.useFakeTimers();
    vi.spyOn(api, "getSettings").mockResolvedValue(makeSettings());
    vi.spyOn(api, "checkAppUpdate").mockResolvedValue({
      current_version: "0.4.6",
      latest_version: null,
      update_available: false,
      status: "up_to_date",
      release_url: null,
      download_url: null,
      asset_name: null,
      published_at: null,
      checked_at: "2026-12-18T12:00:00Z",
      repo: "OatiesMilk/genshin-companion",
      message: null,
    });
    vi.spyOn(api, "getAppUpdateStatus").mockResolvedValue({
      state: "idle",
      target_version: null,
      asset_name: null,
      downloaded_bytes: 0,
      total_bytes: null,
      progress_percent: null,
      message: null,
      can_auto_update: false,
      install_mode: "dev",
    });

    const getMapSpy = vi
      .spyOn(api, "getMapAssetsStatus")
      .mockResolvedValueOnce(
        makeMapStatus({
          state: "completed",
          local_version: "new_ver_999",
          latest_version: "new_ver_999",
          update_available: false,
          progress_percent: 100,
          stage: "Map data updated.",
        })
      );
    const syncSpy = vi.spyOn(api, "syncMapAssets").mockResolvedValue(
      makeMapStatus({
        state: "syncing",
        progress_percent: 12,
        stage: "Downloading Teyvat map tiles (10/80)...",
      })
    );

    const onMapAssetsSynced = vi.fn();

    root = createRoot(container);
    await act(async () => {
      root?.render(
        <SettingsModal
          open={true}
          onClose={() => {}}
          mapAssetsStatus={makeMapStatus()}
          onMapAssetsSynced={onMapAssetsSynced}
        />
      );
    });

    expect(container.textContent).toContain("Map Data Updates");
    expect(container.textContent).toContain("New HoYoLAB map data available.");

    const updateBtn = Array.from(container.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Update Map Data")
    );
    expect(updateBtn).toBeTruthy();

    await act(async () => {
      updateBtn?.click();
    });

    expect(syncSpy).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain("Downloading Teyvat map tiles");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });

    expect(getMapSpy).toHaveBeenCalled();
    expect(onMapAssetsSynced).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain("Map data updated.");
  });

  it("app harness completes sync and refreshes map even after closing Settings and collapsing sidebar, and ignores deferred startup idle", async () => {
    vi.useFakeTimers();
    const layersSpy = stubCommonHarnessApis();

    let resolveStartup!: (status: MapAssetsStatusResponse) => void;
    const startupPromise = new Promise<MapAssetsStatusResponse>((resolve) => {
      resolveStartup = resolve;
    });

    const completedStatus = makeMapStatus({
      state: "completed",
      local_version: "new_ver_999",
      latest_version: "new_ver_999",
      update_available: false,
      progress_percent: 100,
      stage: "Map data updated.",
    });

    const getMapSpy = vi
      .spyOn(api, "getMapAssetsStatus")
      .mockReturnValueOnce(startupPromise)
      .mockResolvedValueOnce(
        makeMapStatus({
          state: "syncing",
          progress_percent: 45,
          stage: "Downloading Teyvat map tiles...",
        })
      )
      .mockResolvedValue(completedStatus);

    const syncSpy = vi.spyOn(api, "syncMapAssets").mockResolvedValue(
      makeMapStatus({
        state: "syncing",
        progress_percent: 5,
        stage: "Fetching HoYoLAB map metadata...",
      })
    );

    root = createRoot(container);
    await act(async () => {
      root?.render(<AppSyncHarness initialSettingsOpen={true} />);
    });

    const initialLayerCalls = layersSpy.mock.calls.length;
    expect(container.querySelector("[data-testid='map-asset-revision']")?.textContent).toBe("0");

    // Start sync BEFORE deferred startup status resolves
    const startBtn = Array.from(container.querySelectorAll("button")).find(
      (b) =>
        b.textContent?.includes("Refresh Map Data") ||
        b.textContent?.includes("Update Map Data")
    );
    expect(startBtn).toBeTruthy();
    await act(async () => {
      startBtn?.click();
    });
    expect(syncSpy).toHaveBeenCalledTimes(1);

    // Late startup response arrives with stale idle -> must be ignored
    await act(async () => {
      resolveStartup(
        makeMapStatus({
          state: "idle",
          update_available: true,
        })
      );
      await Promise.resolve();
    });

    // Close Settings and collapse Sidebar while sync is in progress
    const closeBtn = container.querySelector<HTMLButtonElement>(
      "button[aria-label='Close settings']"
    );
    const collapseBtn = container.querySelector<HTMLButtonElement>(
      "button[aria-label='Collapse Sidebar']"
    );
    expect(closeBtn).toBeTruthy();
    expect(collapseBtn).toBeTruthy();
    await act(async () => {
      closeBtn?.click();
      collapseBtn?.click();
    });
    expect(
      container.querySelector("button[aria-label='Expand sidebar panel']")
    ).toBeTruthy();
    expect(container.textContent).not.toContain("Map Data Updates");

    // Poll 1 -> syncing (still running)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1050);
    });
    expect(container.querySelector("[data-testid='map-asset-revision']")?.textContent).toBe("0");

    // Poll 2 -> completed -> single revision bump, layer reload, cleared badge
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1050);
    });
    expect(container.querySelector("[data-testid='map-asset-revision']")?.textContent).toBe("1");
    expect(layersSpy.mock.calls.length).toBe(initialLayerCalls + 1);
    expect(container.textContent).not.toContain("Map Update");

    // Advancing timers further makes zero additional polls
    const pollsAtCompletion = getMapSpy.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3500);
    });
    expect(getMapSpy.mock.calls.length).toBe(pollsAtCompletion);
    expect(container.querySelector("[data-testid='map-asset-revision']")?.textContent).toBe("1");
  });

  it("app harness stops polling without refreshing when background sync ends in error", async () => {
    vi.useFakeTimers();
    const layersSpy = stubCommonHarnessApis();

    const getMapSpy = vi
      .spyOn(api, "getMapAssetsStatus")
      .mockResolvedValueOnce(makeMapStatus({ state: "idle", update_available: true }))
      .mockResolvedValue(
        makeMapStatus({
          state: "error",
          update_available: true,
          error: "CDN failure",
          stage: "Map update failed.",
        })
      );

    vi.spyOn(api, "syncMapAssets").mockResolvedValue(
      makeMapStatus({
        state: "syncing",
        progress_percent: 10,
        stage: "Downloading Teyvat map tiles...",
      })
    );

    root = createRoot(container);
    await act(async () => {
      root?.render(<AppSyncHarness initialSettingsOpen={true} />);
    });

    const initialLayerCalls = layersSpy.mock.calls.length;
    const updateBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Update Map Data")
    );
    await act(async () => {
      updateBtn?.click();
    });

    const closeBtn = container.querySelector<HTMLButtonElement>(
      "button[aria-label='Close settings']"
    );
    const collapseBtn = container.querySelector<HTMLButtonElement>(
      "button[aria-label='Collapse Sidebar']"
    );
    expect(closeBtn).toBeTruthy();
    expect(collapseBtn).toBeTruthy();
    await act(async () => {
      closeBtn?.click();
      collapseBtn?.click();
    });
    expect(
      container.querySelector("button[aria-label='Expand sidebar panel']")
    ).toBeTruthy();
    expect(container.textContent).not.toContain("Map Data Updates");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1050);
    });

    const pollsAfterError = getMapSpy.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3500);
    });

    expect(getMapSpy.mock.calls.length).toBe(pollsAfterError);
    expect(container.querySelector("[data-testid='map-asset-revision']")?.textContent).toBe("0");
    expect(layersSpy.mock.calls.length).toBe(initialLayerCalls);
  });

  it("opens Settings directly from collapsed Map Update pill and hides pill when up to date", async () => {
    stubCommonHarnessApis();
    const getMapSpy = vi
      .spyOn(api, "getMapAssetsStatus")
      .mockResolvedValueOnce(makeMapStatus({ state: "idle", update_available: true }))
      .mockResolvedValueOnce(
        makeMapStatus({
          state: "idle",
          local_version: "new_ver_999",
          latest_version: "new_ver_999",
          update_available: false,
        })
      );

    // 1. Collapsed with update available -> pill opens Settings immediately
    root = createRoot(container);
    await act(async () => {
      root?.render(<AppSyncHarness initialCollapsed={true} />);
    });

    const hudBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Map Update")
    );
    expect(hudBtn).toBeTruthy();

    await act(async () => {
      hudBtn?.click();
    });

    expect(container.textContent).toContain("Map Data Updates");
    expect(container.textContent).toContain("Update Map Data");

    // 2. Collapsed with no update available -> pill is absent
    await act(async () => {
      root?.unmount();
    });
    root = createRoot(container);
    await act(async () => {
      root?.render(<AppSyncHarness initialCollapsed={true} />);
    });

    expect(getMapSpy).toHaveBeenCalledTimes(2);
    const hiddenPill = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Map Update")
    );
    expect(hiddenPill).toBeUndefined();
  });
});
