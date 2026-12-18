import { useCallback, useEffect, useRef, useState } from "react";
import { ExplorationMap } from "./components/ExplorationMap";
import { Sidebar, type SidebarTab } from "./components/Sidebar";
import { useArtifacts } from "./hooks/useArtifacts";
import { useDesktopOverlay } from "./hooks/useDesktopOverlay";
import { useExplorationMap } from "./hooks/useExplorationMap";
import { useIntervalTick } from "./hooks/useIntervalTick";
import { useMapAssetsSync } from "./hooks/useMapAssetsSync";
import { useTheme } from "./hooks/useTheme";
import { useWebSocket } from "./hooks/useWebSocket";
import { api } from "./lib/api";
import {
  getGroupedTimerExpiryTriggerKey,
  getOverlayExpiryTriggerKey,
  refreshOverlayThenTimers,
} from "./lib/m4Helpers";
import { shouldTriggerPlannerRollover } from "./lib/resin";
import {
  isAuthExpiryError,
  isUnconfiguredCookiesError,
} from "./lib/welcomeState";
import type {
  AppSettingsResponse,
  AscensionCalculateRequest,
  CharacterBuildCreate,
  CharacterBuildResponse,
  CharacterBuildUpdate,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  NotesResponse,
  PlannerCatalogResponse,
  PlannerRosterResponse,
  PlannerTodayResponse,
  PlayerPosition,
  TimerCreate,
  TimerPreset,
  TimerResponse,
  TrackerStatusResponse,
  WeaponBuildCreate,
  WeaponBuildResponse,
  WeaponBuildUpdate,
  WeaponCalculateRequest,
  WeaponRosterResponse,
} from "./types/api";

export function App() {
  const nowMs = useIntervalTick(1000);
  const { theme, toggleTheme } = useTheme();

  const compact = useDesktopOverlay();
  const [overlayPanel, setOverlayPanel] = useState(false);
  const [desktopCollapsed, setDesktopCollapsed] = useState(false);
  const sidebarCollapsed = compact ? !overlayPanel : desktopCollapsed;
  const [activeTab, setActiveTab] = useState<SidebarTab>("daily");
  const [settingsOpen, setSettingsOpen] = useState(false);

  const [notes, setNotes] = useState<NotesResponse | null>(null);
  const [notesLoading, setNotesLoading] = useState(true);
  const [notesError, setNotesError] = useState<string | null>(null);
  const [refreshingNotes, setRefreshingNotes] = useState(false);
  const [artifactHotkeyOverride, setArtifactHotkeyOverride] = useState<
    string | null
  >(null);

  const [today, setToday] = useState<PlannerTodayResponse | null>(null);
  const [catalog, setCatalog] = useState<PlannerCatalogResponse | null>(null);
  const [goals, setGoals] = useState<FarmingGoalResponse[]>([]);
  const [roster, setRoster] = useState<PlannerRosterResponse | null>(null);
  const [rosterLoading, setRosterLoading] = useState(true);
  const [builds, setBuilds] = useState<CharacterBuildResponse[]>([]);
  const [weaponRoster, setWeaponRoster] =
    useState<WeaponRosterResponse | null>(null);
  const [weaponRosterLoading, setWeaponRosterLoading] = useState(true);
  const [weaponBuilds, setWeaponBuilds] = useState<WeaponBuildResponse[]>([]);
  const [plannerLoading, setPlannerLoading] = useState(true);

  const [timers, setTimers] = useState<TimerResponse[]>([]);
  const [presets, setPresets] = useState<TimerPreset[]>([]);

  const lastRolloverKeyRef = useRef<string | null>(null);
  const rolloverInFlightRef = useRef(false);
  const rolloverRetryAfterRef = useRef(0);
  const lastOverlayExpiryKeyRef = useRef<string | null>(null);
  const overlayExpiryInFlightRef = useRef(false);
  const lastGroupedTimerExpiryKeyRef = useRef<string | null>(null);
  const groupedTimerExpiryInFlightRef = useRef(false);
  const notesRequestEpochRef = useRef(0);
  const liveDisconnectedRef = useRef(false);

  const handleNotesUpdate = useCallback((nextNotes: NotesResponse) => {
    if (liveDisconnectedRef.current && !nextNotes.is_mock) {
      setNotes(null);
      setNotesLoading(false);
      return;
    }
    setNotes(nextNotes);
    setNotesError(null);
    setNotesLoading(false);
  }, []);

  const handleWsServerError = useCallback((detail: string) => {
    if (
      isUnconfiguredCookiesError(new Error(detail)) ||
      isAuthExpiryError(detail)
    ) {
      setNotes(null);
    }
    setNotesError(detail);
    setNotesLoading(false);
  }, []);

  const {
    artifacts,
    selectedArtifact,
    loading: artifactsLoading,
    scanning: artifactScanning,
    exporting: artifactExporting,
    error: artifactError,
    hotkeyLabel: artifactHotkeyLabel,
    setSelectedId: setSelectedArtifactId,
    scanNow: handleScanArtifact,
    deleteItem: handleDeleteArtifact,
    clearHistory: handleClearArtifactHistory,
    exportGood: handleExportArtifactsGood,
    handleWsArtifact,
    handleWsArtifactError,
  } = useArtifacts();

  const playerPosHandlerRef = useRef<(pos: PlayerPosition) => void>(() => {});
  const trackerStatusHandlerRef = useRef<(status: TrackerStatusResponse) => void>(
    () => {}
  );

  const { connectionState } = useWebSocket({
    onNotesUpdate: handleNotesUpdate,
    onServerError: handleWsServerError,
    onArtifactScanned: handleWsArtifact,
    onArtifactError: handleWsArtifactError,
    onPlayerPosition: (pos) => playerPosHandlerRef.current(pos),
    onTrackerStatus: (status) => trackerStatusHandlerRef.current(status),
  });

  const handleMaterialNodeChanged = useCallback(async () => {
    const [buildsRes, timersRes] = await Promise.allSettled([
      api.getBuilds(),
      api.getTimers(),
    ]);
    if (buildsRes.status === "fulfilled") {
      setBuilds(buildsRes.value);
    }
    if (timersRes.status === "fulfilled") {
      setTimers(timersRes.value);
    }
  }, []);

  const explorationMap = useExplorationMap({
    wsState: connectionState,
    onMaterialNodeChanged: handleMaterialNodeChanged,
  });
  const { activeMaterialOverlay, refreshMaterialOverlay, refreshMapAssets } =
    explorationMap;
  playerPosHandlerRef.current = explorationMap.handleWsPlayerPosition;
  trackerStatusHandlerRef.current = explorationMap.handleWsTrackerStatus;

  const { mapAssetsStatus, updateMapAssetsStatus } = useMapAssetsSync({
    onSynced: () => {
      void refreshMapAssets();
    },
  });

  const loadPlannerState = useCallback(async () => {
    const [todayRes, goalsRes, buildsRes, weaponBuildsRes] =
      await Promise.allSettled([
        api.getPlannerToday(),
        api.getGoals(),
        api.getBuilds(),
        api.getWeaponBuilds(),
      ]);
    if (todayRes.status === "fulfilled") {
      setToday(todayRes.value);
    }
    if (goalsRes.status === "fulfilled") {
      setGoals(goalsRes.value);
    }
    if (buildsRes.status === "fulfilled") {
      setBuilds(buildsRes.value);
    }
    if (weaponBuildsRes.status === "fulfilled") {
      setWeaponBuilds(weaponBuildsRes.value);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const requestEpoch = ++notesRequestEpochRef.current;

    void api
      .getNotes(false)
      .then((nextNotes) => {
        if (!active || requestEpoch !== notesRequestEpochRef.current) {
          return;
        }
        if (liveDisconnectedRef.current && !nextNotes.is_mock) {
          setNotes(null);
        } else {
          setNotes(nextNotes);
          setNotesError(null);
        }
      })
      .catch((err: unknown) => {
        if (!active || requestEpoch !== notesRequestEpochRef.current) {
          return;
        }
        if (isUnconfiguredCookiesError(err) || isAuthExpiryError(err)) {
          setNotes(null);
        }
        setNotesError(
          err instanceof Error ? err.message : "Failed to load notes."
        );
      })
      .finally(() => {
        if (active && requestEpoch === notesRequestEpochRef.current) {
          setNotesLoading(false);
        }
      });

    async function bootstrap() {
      const [
        todayRes,
        catalogRes,
        goalsRes,
        rosterRes,
        buildsRes,
        weaponRosterRes,
        weaponBuildsRes,
        timersRes,
        presetsRes,
      ] = await Promise.allSettled([
        api.getPlannerToday(),
        api.getPlannerCatalog(),
        api.getGoals(),
        api.getRoster(false),
        api.getBuilds(),
        api.getWeaponRoster(false),
        api.getWeaponBuilds(),
        api.getTimers(),
        api.getTimerPresets(),
      ]);

      if (!active) return;

      if (todayRes.status === "fulfilled") {
        setToday(todayRes.value);
      }
      if (catalogRes.status === "fulfilled") {
        setCatalog(catalogRes.value);
      }
      if (goalsRes.status === "fulfilled") {
        setGoals(goalsRes.value);
      }
      if (rosterRes.status === "fulfilled") {
        setRoster(rosterRes.value);
      }
      setRosterLoading(false);
      if (buildsRes.status === "fulfilled") {
        setBuilds(buildsRes.value);
      }
      if (weaponRosterRes.status === "fulfilled") {
        setWeaponRoster(weaponRosterRes.value);
      }
      setWeaponRosterLoading(false);
      if (weaponBuildsRes.status === "fulfilled") {
        setWeaponBuilds(weaponBuildsRes.value);
      }
      setPlannerLoading(false);

      if (timersRes.status === "fulfilled") {
        setTimers(timersRes.value);
      }
      if (presetsRes.status === "fulfilled") {
        setPresets(presetsRes.value);
      }
    }

    void bootstrap();
    return () => {
      active = false;
    };
  }, []);

  // Automatically re-fetch /api/planner/today, builds, weapon builds & weapon roster once per daily/weekly reset rollover,
  // retrying with a 15s backoff if the backend is temporarily unreachable.
  useEffect(() => {
    if (rolloverInFlightRef.current || nowMs < rolloverRetryAfterRef.current) {
      return;
    }
    const rolloverKey = shouldTriggerPlannerRollover(
      today,
      nowMs,
      lastRolloverKeyRef.current
    );
    if (!rolloverKey) return;

    rolloverInFlightRef.current = true;
    void Promise.all([
      api.getPlannerToday(),
      api.getBuilds(),
      api.getWeaponBuilds(),
      api.getWeaponRoster(false),
    ])
      .then(([nextToday, nextBuilds, nextWeaponBuilds, nextWeaponRoster]) => {
        lastRolloverKeyRef.current = rolloverKey;
        rolloverRetryAfterRef.current = 0;
        setToday(nextToday);
        setBuilds(nextBuilds);
        setWeaponBuilds(nextWeaponBuilds);
        setWeaponRoster(nextWeaponRoster);
      })
      .catch(() => {
        // Leave lastRolloverKeyRef unset so the rollover refresh retries after backoff
        rolloverRetryAfterRef.current = Date.now() + 15_000;
      })
      .finally(() => {
        rolloverInFlightRef.current = false;
      });
  }, [today, nowMs]);

  // Auto-uncollect polling on expiry: re-fetch active material overlay once when any collected node's respawn_at <= nowMs
  useEffect(() => {
    const overlay = activeMaterialOverlay;
    if (!overlay || overlayExpiryInFlightRef.current) {
      if (!overlay) {
        lastOverlayExpiryKeyRef.current = null;
      }
      return;
    }

    const expiryKey = getOverlayExpiryTriggerKey(overlay, nowMs);
    if (!expiryKey || lastOverlayExpiryKeyRef.current === expiryKey) {
      return;
    }

    lastOverlayExpiryKeyRef.current = expiryKey;
    overlayExpiryInFlightRef.current = true;

    void refreshOverlayThenTimers(
      overlay.material_key,
      refreshMaterialOverlay,
      api.getTimers
    )
      .then(({ overlay: refreshedOverlay, timers: nextTimers }) => {
        if (refreshedOverlay === null) {
          lastOverlayExpiryKeyRef.current = null;
        }
        if (nextTimers !== null) {
          setTimers(nextTimers);
        }
      })
      .catch(() => {
        lastOverlayExpiryKeyRef.current = null;
      })
      .finally(() => {
        overlayExpiryInFlightRef.current = false;
      });
  }, [activeMaterialOverlay, refreshMaterialOverlay, nowMs]);

  // Grouped timer deadline reconciliation: even when the material overlay is closed or after reload,
  // re-fetch timers once any grouped material timer's expires_at <= nowMs so partial expiry advances.
  useEffect(() => {
    if (groupedTimerExpiryInFlightRef.current) {
      return;
    }
    const expiryKey = getGroupedTimerExpiryTriggerKey(timers, nowMs);
    if (!expiryKey) {
      lastGroupedTimerExpiryKeyRef.current = null;
      return;
    }
    if (lastGroupedTimerExpiryKeyRef.current === expiryKey) {
      return;
    }

    lastGroupedTimerExpiryKeyRef.current = expiryKey;
    groupedTimerExpiryInFlightRef.current = true;

    void api
      .getTimers()
      .then((nextTimers) => {
        setTimers(nextTimers);
      })
      .catch(() => {
        lastGroupedTimerExpiryKeyRef.current = null;
      })
      .finally(() => {
        groupedTimerExpiryInFlightRef.current = false;
      });
  }, [timers, nowMs]);

  const handleRefreshNotes = useCallback(async () => {
    const requestEpoch = ++notesRequestEpochRef.current;
    setRefreshingNotes(true);
    try {
      const fresh = await api.getNotes(true);
      if (
        requestEpoch !== notesRequestEpochRef.current ||
        (liveDisconnectedRef.current && !fresh.is_mock)
      ) {
        return;
      }
      setNotes(fresh);
      setNotesError(null);
    } catch (err) {
      if (requestEpoch !== notesRequestEpochRef.current) {
        return;
      }
      if (isUnconfiguredCookiesError(err) || isAuthExpiryError(err)) {
        setNotes(null);
      }
      setNotesError(
        err instanceof Error ? err.message : "Failed to refresh notes."
      );
    } finally {
      if (requestEpoch === notesRequestEpochRef.current) {
        setRefreshingNotes(false);
        setNotesLoading(false);
      }
    }
  }, []);

  const handleSettingsLoaded = useCallback(
    (nextSettings: AppSettingsResponse | null) => {
      if (!nextSettings) return;
      const isDisconnected =
        !nextSettings.mock_mode && !nextSettings.has_hoyolab_cookies;
      liveDisconnectedRef.current = isDisconnected;
      if (isDisconnected) {
        notesRequestEpochRef.current += 1;
        setNotes(null);
        setNotesLoading(false);
        setRefreshingNotes(false);
      }
    },
    []
  );

  const handleSettingsChanged = useCallback(
    async (nextSettings: AppSettingsResponse | null) => {
      notesRequestEpochRef.current += 1;
      setRefreshingNotes(false);
      setNotesLoading(false);

      const isDisconnected = Boolean(
        nextSettings &&
          !nextSettings.mock_mode &&
          !nextSettings.has_hoyolab_cookies
      );
      liveDisconnectedRef.current = isDisconnected;
      if (isDisconnected) {
        setNotes(null);
        setNotesError(null);
      }
      if (nextSettings?.artifact_hotkey?.trim()) {
        setArtifactHotkeyOverride(
          nextSettings.artifact_hotkey.trim().toUpperCase()
        );
      }

      const [todayRes, rosterRes, weaponRosterRes, artifactConfigRes] =
        await Promise.allSettled([
          api.getPlannerToday(),
          api.getRoster(false),
          api.getWeaponRoster(false),
          api.getArtifactConfig(),
        ]);

      if (todayRes.status === "fulfilled") {
        setToday(todayRes.value);
      }
      if (rosterRes.status === "fulfilled") {
        setRoster(rosterRes.value);
      }
      if (weaponRosterRes.status === "fulfilled") {
        setWeaponRoster(weaponRosterRes.value);
      }
      if (
        artifactConfigRes.status === "fulfilled" &&
        artifactConfigRes.value.hotkey.trim().length > 0
      ) {
        setArtifactHotkeyOverride(
          artifactConfigRes.value.hotkey.trim().toUpperCase()
        );
      }
    },
    []
  );

  const handleCreateGoal = async (payload: FarmingGoalCreate) => {
    await api.createGoal(payload);
    await loadPlannerState();
  };

  const handleUpdateGoal = async (
    goalId: number,
    payload: FarmingGoalUpdate
  ) => {
    await api.updateGoal(goalId, payload);
    await loadPlannerState();
  };

  const handleDeleteGoal = async (goalId: number) => {
    await api.deleteGoal(goalId);
    await loadPlannerState();
  };

  const handleRefreshRoster = async () => {
    setRosterLoading(true);
    try {
      const nextRoster = await api.getRoster(true);
      setRoster(nextRoster);
    } finally {
      setRosterLoading(false);
    }
  };

  const handleCalculateAscension = useCallback(
    (payload: AscensionCalculateRequest) => {
      return api.calculateAscension(payload);
    },
    []
  );

  const handleCreateBuild = async (payload: CharacterBuildCreate) => {
    await api.createBuild(payload);
    const nextBuilds = await api.getBuilds();
    setBuilds(nextBuilds);
  };

  const handleUpdateBuild = async (
    buildId: number,
    payload: CharacterBuildUpdate
  ) => {
    await api.updateBuild(buildId, payload);
    const nextBuilds = await api.getBuilds();
    setBuilds(nextBuilds);
  };

  const handleUpdateBuildMaterial = async (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => {
    const updated = await api.updateBuildMaterial(
      buildId,
      materialKey,
      ownedCount
    );
    setBuilds((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
  };

  const handleDeleteBuild = async (buildId: number) => {
    await api.deleteBuild(buildId);
    const nextBuilds = await api.getBuilds();
    setBuilds(nextBuilds);
  };

  const handleRefreshWeaponRoster = async () => {
    setWeaponRosterLoading(true);
    try {
      const nextRoster = await api.getWeaponRoster(true);
      setWeaponRoster(nextRoster);
    } finally {
      setWeaponRosterLoading(false);
    }
  };

  const handleCalculateWeaponAscension = useCallback(
    (payload: WeaponCalculateRequest) => {
      return api.calculateWeaponAscension(payload);
    },
    []
  );

  const handleCreateWeaponBuild = async (payload: WeaponBuildCreate) => {
    await api.createWeaponBuild(payload);
    const nextBuilds = await api.getWeaponBuilds();
    setWeaponBuilds(nextBuilds);
  };

  const handleUpdateWeaponBuild = async (
    buildId: number,
    payload: WeaponBuildUpdate
  ) => {
    await api.updateWeaponBuild(buildId, payload);
    const nextBuilds = await api.getWeaponBuilds();
    setWeaponBuilds(nextBuilds);
  };

  const handleUpdateWeaponBuildMaterial = async (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => {
    const updated = await api.updateWeaponBuildMaterial(
      buildId,
      materialKey,
      ownedCount
    );
    setWeaponBuilds((prev) =>
      prev.map((b) => (b.id === updated.id ? updated : b))
    );
  };

  const handleDeleteWeaponBuild = async (buildId: number) => {
    await api.deleteWeaponBuild(buildId);
    const nextBuilds = await api.getWeaponBuilds();
    setWeaponBuilds(nextBuilds);
  };

  const handleCreateTimer = async (payload: TimerCreate) => {
    await api.createTimer(payload);
    const nextTimers = await api.getTimers();
    setTimers(nextTimers);
  };

  const handleDeleteTimer = async (timerId: number) => {
    await api.deleteTimer(timerId);
    const nextTimers = await api.getTimers();
    setTimers(nextTimers);
  };

  return (
    <main className="h-screen w-screen overflow-hidden flex bg-ui-canvas text-ui-primary transition-colors duration-200">
      <ExplorationMap
        compact={compact}
        sidebarCollapsed={sidebarCollapsed}
        wsState={connectionState}
        serverDay={today?.server_day}
        serverTimezone={today?.server_timezone}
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
        nowMs={nowMs}
        activeMaterialOverlay={explorationMap.activeMaterialOverlay}
        materialOverlayLoading={explorationMap.materialOverlayLoading}
        materialOverlayFocusSeq={explorationMap.materialOverlayFocusSeq}
        onClearMaterialOverlay={explorationMap.clearMaterialOverlay}
        onCollectMaterialNode={explorationMap.collectMaterialNode}
        onUncollectMaterialNode={explorationMap.uncollectMaterialNode}
      />

      <Sidebar
        collapsed={sidebarCollapsed}
        compact={compact}
        onToggleCollapse={() => compact ? setOverlayPanel(c => !c) : setDesktopCollapsed(c => !c)}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        theme={theme}
        onToggleTheme={toggleTheme}
        wsState={connectionState}
        notes={notes}
        notesLoading={notesLoading}
        notesError={notesError}
        refreshingNotes={refreshingNotes}
        onRefreshNotes={handleRefreshNotes}
        onSettingsLoaded={handleSettingsLoaded}
        onSettingsChanged={handleSettingsChanged}
        today={today}
        catalog={catalog}
        goals={goals}
        plannerLoading={plannerLoading}
        onCreateGoal={handleCreateGoal}
        onUpdateGoal={handleUpdateGoal}
        onDeleteGoal={handleDeleteGoal}
        roster={roster}
        rosterLoading={rosterLoading}
        onRefreshRoster={handleRefreshRoster}
        builds={builds}
        onCalculateAscension={handleCalculateAscension}
        onCreateBuild={handleCreateBuild}
        onUpdateBuild={handleUpdateBuild}
        onUpdateBuildMaterial={handleUpdateBuildMaterial}
        onDeleteBuild={handleDeleteBuild}
        activeMaterialOverlay={explorationMap.activeMaterialOverlay}
        onShowMaterialOnMap={explorationMap.showMaterialOnMap}
        weaponRoster={weaponRoster}
        weaponRosterLoading={weaponRosterLoading}
        onRefreshWeaponRoster={handleRefreshWeaponRoster}
        weaponBuilds={weaponBuilds}
        onCalculateWeaponAscension={handleCalculateWeaponAscension}
        onCreateWeaponBuild={handleCreateWeaponBuild}
        onUpdateWeaponBuild={handleUpdateWeaponBuild}
        onUpdateWeaponBuildMaterial={handleUpdateWeaponBuildMaterial}
        onDeleteWeaponBuild={handleDeleteWeaponBuild}
        timers={timers}
        presets={presets}
        onCreateTimer={handleCreateTimer}
        onDeleteTimer={handleDeleteTimer}
        artifacts={artifacts}
        selectedArtifact={selectedArtifact}
        artifactsLoading={artifactsLoading}
        artifactScanning={artifactScanning}
        artifactExporting={artifactExporting}
        artifactError={artifactError}
        artifactHotkeyLabel={artifactHotkeyOverride ?? artifactHotkeyLabel}
        onSelectArtifact={setSelectedArtifactId}
        onScanArtifact={handleScanArtifact}
        onDeleteArtifact={handleDeleteArtifact}
        onClearArtifactHistory={handleClearArtifactHistory}
        onExportArtifactsGood={handleExportArtifactsGood}
        nowMs={nowMs}
        settingsOpen={settingsOpen}
        onSettingsOpenChange={setSettingsOpen}
        mapAssetsStatus={mapAssetsStatus}
        onMapAssetsStatusChange={updateMapAssetsStatus}
        onMapAssetsSynced={() => {
          void refreshMapAssets();
        }}
      />
    </main>
  );
}

export default App;
