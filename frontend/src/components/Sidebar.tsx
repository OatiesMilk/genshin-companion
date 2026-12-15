import { useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Droplets,
  Moon,
  RefreshCw,
  Settings,
  Sparkles,
  Sun,
  Target,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { ThemeMode } from "../hooks/useTheme";
import type { WsConnectionState } from "../hooks/useWebSocket";
import { formatMS, interpolateResin } from "../lib/resin";
import type {
  ArtifactScanRequest,
  AscensionCalculateRequest,
  AscensionCalculateResponse,
  CharacterBuildCreate,
  CharacterBuildResponse,
  CharacterBuildUpdate,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  MaterialOverlayResponse,
  NotesResponse,
  PlannerCatalogResponse,
  PlannerRosterResponse,
  PlannerTodayResponse,
  ScannedArtifact,
  TimerCreate,
  TimerPreset,
  TimerResponse,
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

export type SidebarTab = "daily" | "planner" | "artifacts" | "timers";

interface SidebarProps {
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
  artifactError: string | null;
  artifactHotkeyLabel: string;
  onSelectArtifact: (artifactId: number) => void;
  onScanArtifact: (
    payload?: ArtifactScanRequest
  ) => Promise<ScannedArtifact | null>;
  onDeleteArtifact: (artifactId: number) => Promise<void>;
  onClearArtifactHistory: () => Promise<void>;
  onExportArtifactsGood: () => Promise<void>;
  nowMs: number;
}

const TABS: { id: SidebarTab; label: string; icon: typeof Droplets }[] = [
  { id: "daily", label: "Daily", icon: Droplets },
  { id: "planner", label: "Planner", icon: Target },
  { id: "artifacts", label: "Artifacts", icon: Sparkles },
  { id: "timers", label: "Timers", icon: Clock },
];

export function Sidebar({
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
}: SidebarProps) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const miniResin = notes ? interpolateResin(notes, nowMs) : null;
  const miniResinPct = miniResin
    ? Math.min(100, (miniResin.effectiveResin / Math.max(1, miniResin.maxResin)) * 100)
    : 0;
  const miniNearCap = miniResin ? miniResin.effectiveResin >= 180 : false;

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onToggleCollapse}
        aria-label="Expand sidebar panel"
        className="ui-glass-bar fixed top-4 right-4 z-30 inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold text-ui-gold-text hover:bg-ui-hover transition-colors duration-150"
      >
        <ChevronLeft className="w-4 h-4" />
        <span>Expand Panel</span>
      </button>
    );
  }

  return (
    <aside
      aria-label="Companion Sidebar"
      className="flex h-full w-[35%] min-w-[400px] max-w-[640px] shrink-0 flex-col bg-ui-surface border-l border-ui-subtle shadow-card transition-colors duration-200"
    >
      {/* Top Status Bar */}
      <header className="shrink-0 border-b border-ui-subtle bg-ui-surface px-4 pt-3 pb-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0 flex items-center gap-2">
            <h1 className="truncate text-[15px] font-bold tracking-tight text-ui-primary">
              Genshin Companion
            </h1>
            {notes?.is_mock && (
              <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-ui-gold-text">
                MOCK
              </span>
            )}
            {notes?.stale && (
              <span className="ui-badge-warn rounded border px-1.5 py-0.5 text-[10px] font-bold tracking-wider">
                STALE
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {/* WebSocket Status Pill (neutral chrome + tiny semantic dot) */}
            <div className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[10px] font-medium bg-ui-inset border border-ui-subtle text-ui-secondary">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  wsState === "live"
                    ? "bg-emerald-500"
                    : wsState === "reconnecting"
                      ? "bg-amber-500 animate-pulse"
                      : "bg-zinc-400"
                }`}
              />
              {wsState === "live" ? (
                <Wifi className="w-3 h-3 hidden" />
              ) : (
                <WifiOff className="w-3 h-3 hidden" />
              )}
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
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-gold-text transition-colors duration-150"
            >
              {theme === "dark" ? (
                <Sun className="w-3.5 h-3.5" />
              ) : (
                <Moon className="w-3.5 h-3.5" />
              )}
            </button>

            {/* Manual Refresh Button */}
            <button
              type="button"
              onClick={onRefreshNotes}
              disabled={refreshingNotes}
              title="Refresh Real-Time Notes"
              aria-label="Refresh Real-Time Notes"
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-primary disabled:opacity-50 transition-colors duration-150"
            >
              <RefreshCw
                className={`w-3.5 h-3.5 ${
                  refreshingNotes ? "animate-spin text-ui-gold-text" : ""
                }`}
              />
            </button>

            {/* Settings & Backup Trigger */}
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              title="Settings & Backup"
              aria-label="Open Settings and Backup"
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-primary transition-colors duration-150"
            >
              <Settings className="w-3.5 h-3.5" />
            </button>

            {/* Collapse Toggle */}
            <button
              type="button"
              onClick={onToggleCollapse}
              title="Collapse Sidebar"
              aria-label="Collapse Sidebar"
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-secondary hover:text-ui-gold-text transition-colors duration-150"
            >
              <ChevronRight className="w-4 h-4" />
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
                className={`flex items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-[11px] font-semibold transition-colors duration-150 ${
                  active
                    ? "bg-ui-card text-ui-primary border border-ui-subtle shadow-card"
                    : "text-ui-secondary hover:text-ui-primary border border-transparent"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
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
            <Droplets className="w-3.5 h-3.5 shrink-0 text-ui-secondary" />
            <span className="text-xs font-bold text-ui-primary tabular-nums shrink-0">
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
            <span className="text-[11px] font-medium text-ui-secondary tabular-nums shrink-0">
              {miniResin.isCapped
                ? "Capped"
                : `+1 in ${formatMS(miniResin.secondsToNextResin)}`}
            </span>
          </button>
        )}
      </header>

      {/* Tab Content */}
      <div className="flex-1 overflow-y-auto teyvat-scroll p-3.5">
        {activeTab === "daily" && (
          <ResinPanel
            notes={notes}
            loading={notesLoading}
            error={notesError}
            nowMs={nowMs}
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

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSettingsSaved={onRefreshNotes}
      />
    </aside>
  );
}
