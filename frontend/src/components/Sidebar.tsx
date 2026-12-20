import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowsClockwise,
  CaretLeft,
  CaretRight,
  Clock,
  GearSix,
  Moon,
  Sparkle,
  Sun,
  Target,
} from "@phosphor-icons/react";
import { ResinIcon } from "./icons/TeyvatIcons";
import { api } from "../lib/api";
import {
  getCommittedSettingsRevision,
  getLatestCommittedSettings,
  readWelcomeDismissed,
  shouldShowWelcomeModal,
  subscribeCommittedSettings,
} from "../lib/welcomeState";
import type { ThemeMode } from "../hooks/useTheme";
import type { ArtifactError } from "../hooks/useArtifacts";
import type { WsConnectionState } from "../hooks/useWebSocket";
import { formatMS, interpolateResin } from "../lib/resin";
import type {
  AppSettingsResponse,
  ArtifactScanRequest,
  AscensionCalculateRequest,
  AscensionCalculateResponse,
  CharacterBuildCreate,
  CharacterBuildResponse,
  CharacterBuildUpdate,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  MapAssetsStatusResponse,
  MaterialOverlayResponse,
  NotesResponse,
  PlannerCatalogResponse,
  PlannerRosterResponse,
  PlannerTodayResponse,
  ScannedArtifact,
  TimerCreate,
  TimerPreset,
  TimerResponse,
  UpdateCheckResponse,
  WeaponBuildCreate,
  WeaponBuildResponse,
  WeaponBuildUpdate,
  WeaponCalculateRequest,
  WeaponCalculateResponse,
  WeaponRosterResponse,
} from "../types/api";
import { ArtifactPanel } from "./ArtifactPanel";
import { PlannerPanel } from "./PlannerPanel";
import { ResinPanel } from "./ResinPanel";
import { SettingsModal } from "./SettingsModal";
import { TimersPanel } from "./TimersPanel";
import { WelcomeModal } from "./WelcomeModal";

export type SidebarTab = "daily" | "planner" | "artifacts" | "timers";

interface SidebarProps {
  compact?: boolean;
  collapsed: boolean;
  onToggleCollapse: () => void;
  activeTab: SidebarTab;
  onTabChange: (tab: SidebarTab) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  wsState: WsConnectionState;
  notes: NotesResponse | null;
  notesLoading: boolean;
  notesError: string | null;
  refreshingNotes: boolean;
  onRefreshNotes: () => void;
  onSettingsLoaded?: (settings: AppSettingsResponse | null) => void;
  onSettingsChanged?: (settings: AppSettingsResponse | null) => void;
  today: PlannerTodayResponse | null;
  catalog: PlannerCatalogResponse | null;
  goals: FarmingGoalResponse[];
  plannerLoading: boolean;
  onCreateGoal: (payload: FarmingGoalCreate) => Promise<void>;
  onUpdateGoal: (goalId: number, payload: FarmingGoalUpdate) => Promise<void>;
  onDeleteGoal: (goalId: number) => Promise<void>;
  roster: PlannerRosterResponse | null;
  rosterLoading: boolean;
  onRefreshRoster: () => Promise<void>;
  builds: CharacterBuildResponse[];
  onCalculateAscension: (
    payload: AscensionCalculateRequest
  ) => Promise<AscensionCalculateResponse>;
  onCreateBuild: (payload: CharacterBuildCreate) => Promise<void>;
  onUpdateBuild: (
    buildId: number,
    payload: CharacterBuildUpdate
  ) => Promise<void>;
  onUpdateBuildMaterial: (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => Promise<void>;
  onDeleteBuild: (buildId: number) => Promise<void>;
  activeMaterialOverlay: MaterialOverlayResponse | null;
  onShowMaterialOnMap: (materialKey: string) => Promise<unknown>;
  weaponRoster?: WeaponRosterResponse | null;
  weaponRosterLoading?: boolean;
  onRefreshWeaponRoster?: () => Promise<void>;
  weaponBuilds?: WeaponBuildResponse[];
  onCalculateWeaponAscension?: (
    payload: WeaponCalculateRequest
  ) => Promise<WeaponCalculateResponse>;
  onCreateWeaponBuild?: (payload: WeaponBuildCreate) => Promise<void>;
  onUpdateWeaponBuild?: (
    buildId: number,
    payload: WeaponBuildUpdate
  ) => Promise<void>;
  onUpdateWeaponBuildMaterial?: (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => Promise<void>;
  onDeleteWeaponBuild?: (buildId: number) => Promise<void>;
  timers: TimerResponse[];
  presets: TimerPreset[];
  onCreateTimer: (payload: TimerCreate) => Promise<void>;
  onDeleteTimer: (timerId: number) => Promise<void>;
  artifacts: ScannedArtifact[];
  selectedArtifact: ScannedArtifact | null;
  artifactsLoading: boolean;
  artifactScanning: boolean;
  artifactExporting: boolean;
  artifactError: ArtifactError | null;
  artifactHotkeyLabel: string;
  onSelectArtifact: (artifactId: number) => void;
  onScanArtifact: (
    payload?: ArtifactScanRequest
  ) => Promise<ScannedArtifact | null>;
  onDeleteArtifact: (artifactId: number) => Promise<boolean>;
  onClearArtifactHistory: () => Promise<boolean>;
  onExportArtifactsGood: () => Promise<void>;
  nowMs: number;
  settingsOpen?: boolean;
  onSettingsOpenChange?: (open: boolean) => void;
  mapAssetsStatus?: MapAssetsStatusResponse | null;
  onMapAssetsStatusChange?: (status: MapAssetsStatusResponse) => void;
  onMapAssetsSynced?: () => void;
}

const TABS: {
  id: SidebarTab;
  label: string;
  icon: typeof ResinIcon | typeof Target;
}[] = [
  { id: "daily", label: "Daily", icon: ResinIcon },
  { id: "planner", label: "Planner", icon: Target },
  { id: "artifacts", label: "Artifacts", icon: Sparkle },
  { id: "timers", label: "Timers", icon: Clock },
];

export function Sidebar({
  compact = false,
  collapsed,
  onToggleCollapse,
  activeTab,
  onTabChange,
  theme,
  onToggleTheme,
  wsState,
  notes,
  notesLoading,
  notesError,
  refreshingNotes,
  onRefreshNotes,
  onSettingsLoaded,
  onSettingsChanged,
  today,
  catalog,
  goals,
  plannerLoading,
  onCreateGoal,
  onUpdateGoal,
  onDeleteGoal,
  roster,
  rosterLoading,
  onRefreshRoster,
  builds,
  onCalculateAscension,
  onCreateBuild,
  onUpdateBuild,
  onUpdateBuildMaterial,
  onDeleteBuild,
  activeMaterialOverlay,
  onShowMaterialOnMap,
  weaponRoster = null,
  weaponRosterLoading = false,
  onRefreshWeaponRoster,
  weaponBuilds = [],
  onCalculateWeaponAscension,
  onCreateWeaponBuild,
  onUpdateWeaponBuild,
  onUpdateWeaponBuildMaterial,
  onDeleteWeaponBuild,
  timers,
  presets,
  onCreateTimer,
  onDeleteTimer,
  artifacts,
  selectedArtifact,
  artifactsLoading,
  artifactScanning,
  artifactExporting,
  artifactError,
  artifactHotkeyLabel,
  onSelectArtifact,
  onScanArtifact,
  onDeleteArtifact,
  onClearArtifactHistory,
  onExportArtifactsGood,
  nowMs,
  settingsOpen: controlledSettingsOpen,
  onSettingsOpenChange,
  mapAssetsStatus = null,
  onMapAssetsStatusChange,
  onMapAssetsSynced,
}: SidebarProps) {
  const [uncontrolledSettingsOpen, setUncontrolledSettingsOpen] =
    useState(false);
  const settingsOpen = controlledSettingsOpen ?? uncontrolledSettingsOpen;
  const setSettingsOpen = useCallback(
    (next: boolean) => {
      setUncontrolledSettingsOpen(next);
      onSettingsOpenChange?.(next);
    },
    [onSettingsOpenChange]
  );
  const [welcomeOpen, setWelcomeOpen] = useState(false);
  const [appSettings, setAppSettings] = useState<
    AppSettingsResponse | null | undefined
  >(undefined);
  const [settingsLoading, setSettingsLoading] = useState(true);
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResponse | null>(null);
  const welcomeEvaluatedRef = useRef(false);
  const settingsEpochRef = useRef(0);

  const loadSettings = useCallback(
    async (options?: { evaluateWelcome?: boolean }) => {
      const epoch = ++settingsEpochRef.current;
      const startRevision = getCommittedSettingsRevision();
      try {
        const res = await api.getSettings();
        if (epoch !== settingsEpochRef.current) {
          return getLatestCommittedSettings();
        }
        const effective =
          getCommittedSettingsRevision() !== startRevision
            ? (getLatestCommittedSettings() ?? res)
            : res;
        setAppSettings(effective);
        setSettingsLoading(false);
        if (options?.evaluateWelcome && !welcomeEvaluatedRef.current) {
          welcomeEvaluatedRef.current = true;
          if (shouldShowWelcomeModal(effective, readWelcomeDismissed())) {
            setWelcomeOpen(true);
          }
        }
        return effective;
      } catch {
        if (epoch !== settingsEpochRef.current) {
          return getLatestCommittedSettings();
        }
        if (getCommittedSettingsRevision() !== startRevision) {
          const committed = getLatestCommittedSettings();
          if (committed) {
            setAppSettings(committed);
            setSettingsLoading(false);
            return committed;
          }
        }
        setAppSettings(null);
        setSettingsLoading(false);
        return null;
      }
    },
    []
  );

  useEffect(() => {
    return subscribeCommittedSettings((updated) => {
      settingsEpochRef.current += 1;
      setAppSettings(updated);
      setSettingsLoading(false);
      onSettingsChanged?.(updated);
      onRefreshNotes();
    });
  }, [onRefreshNotes, onSettingsChanged]);

  useEffect(() => {
    let cancelled = false;
    const epoch = ++settingsEpochRef.current;
    const startRevision = getCommittedSettingsRevision();
    void api
      .getSettings()
      .then((res) => {
        if (cancelled || epoch !== settingsEpochRef.current) {
          return;
        }
        const effective =
          getCommittedSettingsRevision() !== startRevision
            ? (getLatestCommittedSettings() ?? res)
            : res;
        setAppSettings(effective);
        setSettingsLoading(false);
        onSettingsLoaded?.(effective);
        if (!welcomeEvaluatedRef.current) {
          welcomeEvaluatedRef.current = true;
          if (shouldShowWelcomeModal(effective, readWelcomeDismissed())) {
            setWelcomeOpen(true);
          }
        }
      })
      .catch(() => {
        if (cancelled || epoch !== settingsEpochRef.current) {
          return;
        }
        if (getCommittedSettingsRevision() !== startRevision) {
          const committed = getLatestCommittedSettings();
          if (committed) {
            setAppSettings(committed);
            setSettingsLoading(false);
            onSettingsLoaded?.(committed);
            return;
          }
        }
        setAppSettings(null);
        setSettingsLoading(false);
        onSettingsLoaded?.(null);
      });
    return () => {
      cancelled = true;
    };
  }, [onSettingsLoaded]);

  const handleSettingsSaved = useCallback(() => {
    const expectedEpoch = settingsEpochRef.current + 1;
    const startRevision = getCommittedSettingsRevision();
    void loadSettings({ evaluateWelcome: false }).then((latest) => {
      if (
        expectedEpoch !== settingsEpochRef.current ||
        getCommittedSettingsRevision() !== startRevision
      ) {
        return;
      }
      onSettingsChanged?.(latest);
      onRefreshNotes();
    });
  }, [loadSettings, onRefreshNotes, onSettingsChanged]);

  useEffect(() => {
    let cancelled = false;
    void api
      .checkAppUpdate()
      .then((info) => {
        if (!cancelled) {
          setUpdateInfo(info);
        }
      })
      .catch(() => {
        // Silent in background when offline or dev backend is unavailable
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const hasHoyolabCookies =
    appSettings === undefined
      ? undefined
      : appSettings === null
        ? null
        : appSettings.has_hoyolab_cookies;
  const miniResin = notes ? interpolateResin(notes, nowMs) : null;
  const miniResinPct = miniResin
    ? Math.min(100, (miniResin.effectiveResin / Math.max(1, miniResin.maxResin)) * 100)
    : 0;
  const miniNearCap = miniResin ? miniResin.effectiveResin >= 180 : false;

  const modals = (
    <>
      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSettingsSaved={handleSettingsSaved}
        updateInfo={updateInfo}
        onUpdateInfoChange={setUpdateInfo}
        mapAssetsStatus={mapAssetsStatus}
        onMapAssetsStatusChange={onMapAssetsStatusChange}
        onMapAssetsSynced={onMapAssetsSynced}
      />

      <WelcomeModal
        open={welcomeOpen}
        settings={appSettings ?? null}
        onClose={() => setWelcomeOpen(false)}
        onSettingsSaved={handleSettingsSaved}
      />
    </>
  );

  if (collapsed) {
    return (
      <>
        <button
          type="button"
          onClick={onToggleCollapse}
          aria-label="Expand sidebar panel"
          className="ui-glass-bar fixed top-4 right-4 z-30 inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-semibold text-ui-gold-text hover:bg-ui-hover transition-colors duration-150"
        >
          <CaretLeft className="w-4 h-4" weight="bold" />
          <span>{compact ? "Panel" : "Expand Panel"}</span>
        </button>
        {modals}
      </>
    );
  }

  return (
    <aside
      aria-label="Companion Sidebar"
      className={`flex h-full shrink-0 flex-col bg-ui-surface border-l border-ui-subtle shadow-card transition-colors duration-200 ${compact ? "absolute inset-0 z-40 w-full" : "w-[35%] min-w-[400px]"}`}
    >
      {/* Top Status Bar */}
      <header className="shrink-0 border-b border-ui-subtle bg-ui-surface px-4 pt-3 pb-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0 flex items-center gap-2">
            <h1 className="truncate text-lg font-bold tracking-tight text-ui-primary">
              Genshin Companion
            </h1>
            {notes?.is_mock && (
              <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 py-0.5 text-xs font-bold tracking-wider text-ui-gold-text">
                MOCK
              </span>
            )}
            {notes?.stale && (
              <span className="ui-badge-warn rounded border px-1.5 py-0.5 text-xs font-bold tracking-wider">
                STALE
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {/* WebSocket Status Pill (neutral chrome + tiny semantic dot) */}
            <div className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium bg-ui-inset border border-ui-subtle text-ui-secondary">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  wsState === "live"
                    ? "bg-emerald-500"
                    : wsState === "reconnecting"
                      ? "bg-amber-500 animate-pulse"
                      : "bg-zinc-400"
                }`}
              />
              <span>
                {wsState === "live"
                  ? "Live"
                  : wsState === "reconnecting"
                    ? "Syncing"
                    : "Offline"}
              </span>
            </div>

            {/* Theme Mode Toggle */}
            <button
              type="button"
              onClick={onToggleTheme}
              title={
                theme === "dark"
                  ? "Switch to Light Mode"
                  : "Switch to Dark Mode"
              }
              aria-label={
                theme === "dark"
                  ? "Switch to Light Mode"
                  : "Switch to Dark Mode"
              }
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-gold-text transition-colors duration-150"
            >
              {theme === "dark" ? (
                <Sun className="w-4 h-4" weight="duotone" />
              ) : (
                <Moon className="w-4 h-4" weight="duotone" />
              )}
            </button>

            {/* Manual Refresh Button */}
            <button
              type="button"
              onClick={onRefreshNotes}
              disabled={refreshingNotes}
              title="Refresh Real-Time Notes"
              aria-label="Refresh Real-Time Notes"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-primary disabled:opacity-50 transition-colors duration-150"
            >
              <ArrowsClockwise
                className={`w-4 h-4 ${
                  refreshingNotes ? "animate-spin text-ui-gold-text" : ""
                }`}
              />
            </button>

            {/* Settings & Backup Trigger */}
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              title={
                updateInfo?.update_available && updateInfo.latest_version
                  ? `Settings & Backup (Update v${updateInfo.latest_version} available)`
                  : "Settings & Backup"
              }
              aria-label={
                updateInfo?.update_available && updateInfo.latest_version
                  ? `Open Settings and Backup (Update v${updateInfo.latest_version} available)`
                  : "Open Settings and Backup"
              }
              className="relative inline-flex h-8 w-8 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-primary transition-colors duration-150"
            >
              <GearSix className="w-4 h-4" weight="duotone" />
              {(updateInfo?.update_available ||
                mapAssetsStatus?.update_available) && (
                <span
                  aria-hidden="true"
                  className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-ui-gold ring-2 ring-[var(--bg-surface)]"
                />
              )}
            </button>

            {/* Collapse Toggle */}
            <button
              type="button"
              onClick={onToggleCollapse}
              title="Collapse Sidebar"
              aria-label="Collapse Sidebar"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-gold-text transition-colors duration-150"
            >
              <CaretRight className="w-4 h-4" weight="bold" />
            </button>
          </div>
        </div>

        {/* 4-Tab Switcher */}
        <nav
          aria-label="Dashboard sections"
          className="mt-2.5 grid grid-cols-4 gap-1 rounded-xl bg-ui-inset border border-ui-subtle p-1"
        >
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onTabChange(tab.id)}
                aria-current={active ? "page" : undefined}
                className={`flex items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-sm font-semibold transition-colors duration-150 ${
                  active
                    ? "bg-ui-card text-ui-primary border border-ui-subtle shadow-card"
                    : "text-ui-secondary hover:text-ui-primary border border-transparent"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{tab.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Glanceable Sticky Mini-Resin Strip (shown on non-Daily tabs) */}
        {activeTab !== "daily" && miniResin && (
          <button
            type="button"
            onClick={() => onTabChange("daily")}
            title="Jump to Daily Resin & Expeditions"
            className="mt-2 flex w-full items-center gap-2.5 rounded-lg bg-ui-card hover:bg-ui-hover border border-ui-subtle px-2.5 py-1.5 text-left transition-colors duration-150"
          >
            <ResinIcon className="w-4 h-4 shrink-0 text-ui-gold-text" />
            <span className="text-sm font-bold text-ui-primary tabular-nums shrink-0">
              {miniResin.effectiveResin}
              <span className="font-medium text-ui-muted">
                /{miniResin.maxResin}
              </span>
            </span>
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ui-inset">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  miniNearCap ? "bg-amber-500" : "bg-ui-gold"
                }`}
                style={{ width: `${miniResinPct}%` }}
              />
            </div>
            <span className="text-sm font-medium text-ui-secondary tabular-nums shrink-0">
              {miniResin.isCapped
                ? "Capped"
                : `+1 in ${formatMS(miniResin.secondsToNextResin)}`}
            </span>
          </button>
        )}
      </header>

      {/* Tab Content */}
      <div key={activeTab} className="flex-1 overflow-y-auto teyvat-scroll p-3.5">
        {activeTab === "daily" && (
          <ResinPanel
            notes={notes}
            loading={notesLoading}
            error={notesError}
            nowMs={nowMs}
            hasHoyolabCookies={hasHoyolabCookies}
            settingsLoading={settingsLoading}
            onOpenSettings={() => setSettingsOpen(true)}
          />
        )}

        {activeTab === "planner" && (
          <PlannerPanel
            today={today}
            catalog={catalog}
            goals={goals}
            loading={plannerLoading}
            onCreateGoal={onCreateGoal}
            onUpdateGoal={onUpdateGoal}
            onDeleteGoal={onDeleteGoal}
            roster={roster}
            rosterLoading={rosterLoading}
            onRefreshRoster={onRefreshRoster}
            builds={builds}
            onCalculateAscension={onCalculateAscension}
            onCreateBuild={onCreateBuild}
            onUpdateBuild={onUpdateBuild}
            onUpdateBuildMaterial={onUpdateBuildMaterial}
            onDeleteBuild={onDeleteBuild}
            activeMaterialOverlay={activeMaterialOverlay}
            onShowMaterialOnMap={onShowMaterialOnMap}
            weaponRoster={weaponRoster}
            weaponRosterLoading={weaponRosterLoading}
            onRefreshWeaponRoster={onRefreshWeaponRoster}
            weaponBuilds={weaponBuilds}
            onCalculateWeaponAscension={onCalculateWeaponAscension}
            onCreateWeaponBuild={onCreateWeaponBuild}
            onUpdateWeaponBuild={onUpdateWeaponBuild}
            onUpdateWeaponBuildMaterial={onUpdateWeaponBuildMaterial}
            onDeleteWeaponBuild={onDeleteWeaponBuild}
          />
        )}

        {activeTab === "artifacts" && (
          <ArtifactPanel
            artifacts={artifacts}
            selectedArtifact={selectedArtifact}
            activeBuilds={builds}
            loading={artifactsLoading}
            scanning={artifactScanning}
            exporting={artifactExporting}
            error={artifactError}
            hotkeyLabel={artifactHotkeyLabel}
            onSelectArtifact={onSelectArtifact}
            onScanNow={onScanArtifact}
            onDeleteArtifact={onDeleteArtifact}
            onClearHistory={onClearArtifactHistory}
            onExportGood={onExportArtifactsGood}
          />
        )}

        {activeTab === "timers" && (
          <TimersPanel
            notes={notes}
            today={today}
            timers={timers}
            presets={presets}
            nowMs={nowMs}
            onCreateTimer={onCreateTimer}
            onDeleteTimer={onDeleteTimer}
          />
        )}
      </div>

      {modals}
    </aside>
  );
}
