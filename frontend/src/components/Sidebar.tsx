import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Droplets,
  RefreshCw,
  Sparkles,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { WsConnectionState } from "../hooks/useWebSocket";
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
import { TimersPanel } from "./TimersPanel";

export type SidebarTab = "resin" | "artifacts" | "timers";

interface SidebarProps {
  collapsed: boolean;
  onToggleCollapse: () => void;
  activeTab: SidebarTab;
  onTabChange: (tab: SidebarTab) => void;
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
  onScanArtifact: (payload?: ArtifactScanRequest) => Promise<ScannedArtifact | null>;
  onDeleteArtifact: (artifactId: number) => Promise<void>;
  onClearArtifactHistory: () => Promise<void>;
  onExportArtifactsGood: () => Promise<void>;
  nowMs: number;
}

const TABS: { id: SidebarTab; label: string; icon: typeof Droplets }[] = [
  { id: "resin", label: "Resin & Farming", icon: Droplets },
  { id: "artifacts", label: "Artifact Scorer", icon: Sparkles },
  { id: "timers", label: "Timers", icon: Clock },
];

export function Sidebar({
  collapsed,
  onToggleCollapse,
  activeTab,
  onTabChange,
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
  if (collapsed) {
    return (
      <button
        type="button"
        onClick={onToggleCollapse}
        aria-label="Expand sidebar panel"
        className="fixed top-4 right-4 z-30 inline-flex items-center gap-2 rounded-xl bg-[#111827]/95 hover:bg-[#161F30] border border-[#D4AF37]/45 px-3.5 py-2 text-xs font-semibold text-[#F0C75E] shadow-2xl backdrop-blur-md transition-colors"
      >
        <ChevronLeft className="w-4 h-4" />
        <span>Expand Panel</span>
      </button>
    );
  }

  return (
    <aside
      aria-label="Companion Sidebar"
      className="flex h-full w-[35%] min-w-[420px] max-w-[680px] shrink-0 flex-col bg-[#111827] border-l border-[#1E293B] shadow-2xl"
    >
      {/* Top Status Bar */}
      <header className="shrink-0 border-b border-[#1E293B] bg-[#0B101B]/70 px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-sm font-bold tracking-tight text-slate-100">
                Genshin Companion
              </h1>
              {notes?.is_mock && (
                <span className="rounded bg-[#D4AF37]/15 border border-[#D4AF37]/40 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-[#F0C75E]">
                  MOCK
                </span>
              )}
              {notes?.stale && (
                <span className="rounded bg-amber-500/15 border border-amber-500/40 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-amber-300">
                  STALE
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {/* WebSocket Status Badge */}
            <div
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold border ${
                wsState === "live"
                  ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-300"
                  : wsState === "reconnecting"
                  ? "bg-amber-500/15 border-amber-500/35 text-amber-300"
                  : "bg-slate-700/40 border-slate-600 text-slate-400"
              }`}
            >
              {wsState === "live" ? (
                <Wifi className="w-3 h-3" />
              ) : (
                <WifiOff className="w-3 h-3" />
              )}
              <span>
                {wsState === "live"
                  ? "Live"
                  : wsState === "reconnecting"
                  ? "Reconnecting"
                  : "Offline"}
              </span>
            </div>

            {/* Manual Refresh Button */}
            <button
              type="button"
              onClick={onRefreshNotes}
              disabled={refreshingNotes}
              title="Refresh Real-Time Notes"
              aria-label="Refresh Real-Time Notes"
              className="inline-flex items-center gap-1 rounded-lg bg-[#161F30] hover:bg-[#1C263B] border border-[#1E293B] px-2 py-1 text-[11px] font-medium text-slate-300 disabled:opacity-50 transition-colors"
            >
              <RefreshCw
                className={`w-3.5 h-3.5 ${refreshingNotes ? "animate-spin text-[#F0C75E]" : ""}`}
              />
              <span>Refresh</span>
            </button>

            {/* Collapse Toggle */}
            <button
              type="button"
              onClick={onToggleCollapse}
              title="Collapse Sidebar"
              aria-label="Collapse Sidebar"
              className="inline-flex items-center justify-center rounded-lg bg-[#161F30] hover:bg-[#1C263B] border border-[#1E293B] p-1 text-slate-300 hover:text-[#F0C75E] transition-colors"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* 3-Tab Switcher */}
        <nav
          aria-label="Dashboard sections"
          className="mt-3 grid grid-cols-3 gap-1.5 rounded-xl bg-[#0B101B] border border-[#1E293B] p-1"
        >
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onTabChange(tab.id)}
                className={`flex items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-[11px] font-semibold transition-colors ${
                  active
                    ? "bg-[#161F30] text-[#F0C75E] border border-[#D4AF37]/35 shadow-sm"
                    : "text-slate-400 hover:text-slate-200 border border-transparent"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span className="truncate">{tab.label}</span>
              </button>
            );
          })}
        </nav>
      </header>

      {/* Tab Content */}
      <div className="flex-1 overflow-y-auto teyvat-scroll p-3.5">
        {activeTab === "resin" && (
          <div className="space-y-3">
            <ResinPanel
              notes={notes}
              loading={notesLoading}
              error={notesError}
              nowMs={nowMs}
            />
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
          </div>
        )}

        {activeTab === "artifacts" && (
          <ArtifactPanel
            artifacts={artifacts}
            selectedArtifact={selectedArtifact}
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
    </aside>
  );
}
