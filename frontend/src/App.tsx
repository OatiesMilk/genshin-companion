import { useCallback, useEffect, useRef, useState } from "react";
import { ExplorationMap } from "./components/ExplorationMap";
import { Sidebar, type SidebarTab } from "./components/Sidebar";
import { useArtifacts } from "./hooks/useArtifacts";
import { useExplorationMap } from "./hooks/useExplorationMap";
import { useIntervalTick } from "./hooks/useIntervalTick";
import { useWebSocket } from "./hooks/useWebSocket";
import { api } from "./lib/api";
import { shouldTriggerPlannerRollover } from "./lib/resin";
import type {
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  NotesResponse,
  PlannerCatalogResponse,
  PlannerTodayResponse,
  PlayerPosition,
  TimerCreate,
  TimerPreset,
  TimerResponse,
  TrackerStatusResponse,
} from "./types/api";

export function App() {
  const nowMs = useIntervalTick(1000);

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [activeTab, setActiveTab] = useState<SidebarTab>("resin");

  const [notes, setNotes] = useState<NotesResponse | null>(null);
  const [notesLoading, setNotesLoading] = useState(true);
  const [notesError, setNotesError] = useState<string | null>(null);
  const [refreshingNotes, setRefreshingNotes] = useState(false);

  const [today, setToday] = useState<PlannerTodayResponse | null>(null);
  const [catalog, setCatalog] = useState<PlannerCatalogResponse | null>(null);
  const [goals, setGoals] = useState<FarmingGoalResponse[]>([]);
  const [plannerLoading, setPlannerLoading] = useState(true);

  const [timers, setTimers] = useState<TimerResponse[]>([]);
  const [presets, setPresets] = useState<TimerPreset[]>([]);

  const lastRolloverKeyRef = useRef<string | null>(null);
  const rolloverInFlightRef = useRef(false);
  const rolloverRetryAfterRef = useRef(0);

  const handleNotesUpdate = useCallback((nextNotes: NotesResponse) => {
    setNotes(nextNotes);
    setNotesError(null);
    setNotesLoading(false);
  }, []);

  const handleWsServerError = useCallback((detail: string) => {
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

  const explorationMap = useExplorationMap({ wsState: connectionState });
  playerPosHandlerRef.current = explorationMap.handleWsPlayerPosition;
  trackerStatusHandlerRef.current = explorationMap.handleWsTrackerStatus;

  const loadPlannerState = useCallback(async () => {
    const [todayRes, goalsRes] = await Promise.allSettled([
      api.getPlannerToday(),
      api.getGoals(),
    ]);
    if (todayRes.status === "fulfilled") {
      setToday(todayRes.value);
    }
    if (goalsRes.status === "fulfilled") {
      setGoals(goalsRes.value);
    }
  }, []);

  useEffect(() => {
    let active = true;

    async function bootstrap() {
      const [
        notesRes,
        todayRes,
        catalogRes,
        goalsRes,
        timersRes,
        presetsRes,
      ] = await Promise.allSettled([
        api.getNotes(false),
        api.getPlannerToday(),
        api.getPlannerCatalog(),
        api.getGoals(),
        api.getTimers(),
        api.getTimerPresets(),
      ]);

      if (!active) return;

      if (notesRes.status === "fulfilled") {
        setNotes(notesRes.value);
        setNotesError(null);
      } else {
        setNotesError(
          notesRes.reason instanceof Error
            ? notesRes.reason.message
            : "Failed to load notes."
        );
      }
      setNotesLoading(false);

      if (todayRes.status === "fulfilled") {
        setToday(todayRes.value);
      }
      if (catalogRes.status === "fulfilled") {
        setCatalog(catalogRes.value);
      }
      if (goalsRes.status === "fulfilled") {
        setGoals(goalsRes.value);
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

  // Automatically re-fetch /api/planner/today once per daily/weekly reset rollover,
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
    void api
      .getPlannerToday()
      .then((nextToday) => {
        lastRolloverKeyRef.current = rolloverKey;
        rolloverRetryAfterRef.current = 0;
        setToday(nextToday);
      })
      .catch(() => {
        // Leave lastRolloverKeyRef unset so the rollover refresh retries after backoff
        rolloverRetryAfterRef.current = Date.now() + 15_000;
      })
      .finally(() => {
        rolloverInFlightRef.current = false;
      });
  }, [today, nowMs]);

  const handleRefreshNotes = async () => {
    setRefreshingNotes(true);
    try {
      const fresh = await api.getNotes(true);
      setNotes(fresh);
      setNotesError(null);
    } catch (err) {
      setNotesError(
        err instanceof Error ? err.message : "Failed to refresh notes."
      );
    } finally {
      setRefreshingNotes(false);
    }
  };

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
    <main className="h-screen w-screen overflow-hidden flex bg-[#0B101B] text-slate-200">
      <ExplorationMap
        sidebarCollapsed={sidebarCollapsed}
        wsState={connectionState}
        serverDay={today?.server_day}
        serverTimezone={today?.server_timezone}
        pins={explorationMap.pins}
        filteredPins={explorationMap.filteredPins}
        pinsLoading={explorationMap.pinsLoading}
        categoryFilter={explorationMap.categoryFilter}
        onCategoryFilterChange={explorationMap.setCategoryFilter}
        hideCollected={explorationMap.hideCollected}
        onHideCollectedChange={explorationMap.setHideCollected}
        searchQuery={explorationMap.searchQuery}
        onSearchQueryChange={explorationMap.setSearchQuery}
        trackerStatus={explorationMap.trackerStatus}
        mapConfig={explorationMap.mapConfig}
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
      />

      <Sidebar
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        wsState={connectionState}
        notes={notes}
        notesLoading={notesLoading}
        notesError={notesError}
        refreshingNotes={refreshingNotes}
        onRefreshNotes={handleRefreshNotes}
        today={today}
        catalog={catalog}
        goals={goals}
        plannerLoading={plannerLoading}
        onCreateGoal={handleCreateGoal}
        onUpdateGoal={handleUpdateGoal}
        onDeleteGoal={handleDeleteGoal}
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
        artifactHotkeyLabel={artifactHotkeyLabel}
        onSelectArtifact={setSelectedArtifactId}
        onScanArtifact={handleScanArtifact}
        onDeleteArtifact={handleDeleteArtifact}
        onClearArtifactHistory={handleClearArtifactHistory}
        onExportArtifactsGood={handleExportArtifactsGood}
        nowMs={nowMs}
      />
    </main>
  );
}

export default App;
