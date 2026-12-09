import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  BookOpen,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  MapPin,
  Minus,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Sword,
  Target,
  Trash2,
  UserPlus,
} from "lucide-react";
import {
  buildPlannerTargetsByDomainId,
  createBuildDraftFromCharacter,
  ELEMENT_FILTERS,
  filterRosterCharacters,
  formatLevelWithAscension,
  isAscensionBoundary,
  toCalculateRequest,
  type BuildDraft,
  type ElementFilter,
  type RosterPickerMode,
} from "../lib/m4Helpers";
import type {
  AscensionCalculateRequest,
  AscensionCalculateResponse,
  CharacterBuildCreate,
  CharacterBuildResponse,
  CharacterBuildUpdate,
  DayOfWeek,
  DomainCategory,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  GoalType,
  MaterialOverlayResponse,
  MaterialRequirementItem,
  PlannerCatalogResponse,
  PlannerRosterResponse,
  PlannerTodayResponse,
  RosterCharacter,
} from "../types/api";

interface PlannerPanelProps {
  today: PlannerTodayResponse | null;
  catalog: PlannerCatalogResponse | null;
  goals: FarmingGoalResponse[];
  loading: boolean;
  onCreateGoal: (payload: FarmingGoalCreate) => Promise<void>;
  onUpdateGoal: (goalId: number, payload: FarmingGoalUpdate) => Promise<void>;
  onDeleteGoal: (goalId: number) => Promise<void>;
  roster?: PlannerRosterResponse | null;
  rosterLoading?: boolean;
  onRefreshRoster?: () => Promise<void>;
  builds?: CharacterBuildResponse[];
  onCalculateAscension?: (
    payload: AscensionCalculateRequest
  ) => Promise<AscensionCalculateResponse>;
  onCreateBuild?: (payload: CharacterBuildCreate) => Promise<void>;
  onUpdateBuild?: (
    buildId: number,
    payload: CharacterBuildUpdate
  ) => Promise<void>;
  onUpdateBuildMaterial?: (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => Promise<void>;
  onDeleteBuild?: (buildId: number) => Promise<void>;
  activeMaterialOverlay?: MaterialOverlayResponse | null;
  onShowMaterialOnMap?: (materialKey: string) => Promise<unknown>;
}

type DomainFilter = "all" | DomainCategory;

const ALL_DAYS: DayOfWeek[] = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

const SHORT_DAY: Record<DayOfWeek, string> = {
  Monday: "Mon",
  Tuesday: "Tue",
  Wednesday: "Wed",
  Thursday: "Thu",
  Friday: "Fri",
  Saturday: "Sat",
  Sunday: "Sun",
};

const SCHEDULE_PRESETS: { label: string; days: DayOfWeek[] }[] = [
  { label: "Mon / Thu", days: ["Monday", "Thursday", "Sunday"] },
  { label: "Tue / Fri", days: ["Tuesday", "Friday", "Sunday"] },
  { label: "Wed / Sat", days: ["Wednesday", "Saturday", "Sunday"] },
];

const ELEMENT_BADGE_CLASSES: Record<string, string> = {
  Pyro: "bg-rose-500/15 border-rose-500/35 text-rose-300",
  Hydro: "bg-sky-500/15 border-sky-500/35 text-sky-300",
  Anemo: "bg-teal-500/15 border-teal-500/35 text-teal-300",
  Electro: "bg-violet-500/15 border-violet-500/35 text-violet-300",
  Dendro: "bg-lime-500/15 border-lime-500/35 text-lime-300",
  Cryo: "bg-cyan-500/15 border-cyan-500/35 text-cyan-200",
  Geo: "bg-amber-500/15 border-amber-500/35 text-amber-300",
};

function getElementBadgeClass(element: string): string {
  return (
    ELEMENT_BADGE_CLASSES[element] ??
    "bg-[#161F30] border-[#1E293B] text-slate-300"
  );
}

function clampInt(val: number, min: number, max: number): number {
  if (!Number.isFinite(val)) return min;
  return Math.min(max, Math.max(min, Math.floor(val)));
}

export function PlannerPanel({
  today,
  catalog,
  goals,
  loading,
  onCreateGoal,
  onUpdateGoal,
  onDeleteGoal,
  roster = null,
  rosterLoading = false,
  onRefreshRoster,
  builds = [],
  onCalculateAscension,
  onCreateBuild,
  onUpdateBuild,
  onUpdateBuildMaterial,
  onDeleteBuild,
  activeMaterialOverlay = null,
  onShowMaterialOnMap,
}: PlannerPanelProps) {
  const [domainFilter, setDomainFilter] = useState<DomainFilter>("all");

  // Smart Character Build Builder state
  const [showBuildBuilder, setShowBuildBuilder] = useState(false);
  const [pickerMode, setPickerMode] = useState<RosterPickerMode>("owned");
  const [rosterSearch, setRosterSearch] = useState("");
  const [elementFilter, setElementFilter] = useState<ElementFilter>("All");
  const [selectedCharacter, setSelectedCharacter] =
    useState<RosterCharacter | null>(null);
  const [buildDraft, setBuildDraft] = useState<BuildDraft | null>(null);
  const [preview, setPreview] = useState<AscensionCalculateResponse | null>(
    null
  );
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [savingBuild, setSavingBuild] = useState(false);
  const [busyBuildIds, setBusyBuildIds] = useState<Record<number, boolean>>({});
  const [busyMaterialKeys, setBusyMaterialKeys] = useState<
    Record<string, boolean>
  >({});
  const [expandedExtraDrawers, setExpandedExtraDrawers] = useState<
    Record<number, boolean>
  >({});
  const [sliderDrafts, setSliderDrafts] = useState<Record<string, number>>({});
  const [editingMaterialKey, setEditingMaterialKey] = useState<string | null>(
    null
  );
  const [editingMaterialText, setEditingMaterialText] = useState<string>("");
  const calcSeqRef = useRef(0);
  const onCalculateAscensionRef = useRef(onCalculateAscension);
  onCalculateAscensionRef.current = onCalculateAscension;

  // Legacy Quick Weapon & Custom Goals state
  const [showLegacyGoalsSection, setShowLegacyGoalsSection] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [goalType, setGoalType] = useState<GoalType>("character");
  const [selectedCatalogKey, setSelectedCatalogKey] = useState<string>("custom");
  const [targetName, setTargetName] = useState("");
  const [materialName, setMaterialName] = useState("");
  const [domainName, setDomainName] = useState("");
  const [openDays, setOpenDays] = useState<DayOfWeek[]>([
    "Monday",
    "Thursday",
    "Sunday",
  ]);
  const [targetCount, setTargetCount] = useState<number>(18);
  const [priority, setPriority] = useState<number>(3);
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [busyGoalIds, setBusyGoalIds] = useState<Record<number, boolean>>({});

  // Default to Pre-Farm mode automatically if roster has 0 owned characters (e.g. catalog_fallback)
  useEffect(() => {
    if (roster && roster.owned_count === 0 && pickerMode === "owned") {
      setPickerMode("prefarm");
    }
  }, [roster, pickerMode]);

  const filteredRoster = useMemo(() => {
    if (!roster) return [];
    return filterRosterCharacters(roster.characters, {
      mode: pickerMode,
      search: rosterSearch,
      element: elementFilter,
    });
  }, [roster, pickerMode, rosterSearch, elementFilter]);

  // Live ascension/talent calculation preview
  useEffect(() => {
    const calculateAscension = onCalculateAscensionRef.current;
    if (!showBuildBuilder || !buildDraft || !calculateAscension) {
      return;
    }

    const seq = ++calcSeqRef.current;
    setPreviewLoading(true);
    setPreviewError(null);

    const timer = window.setTimeout(() => {
      void calculateAscension(toCalculateRequest(buildDraft))
        .then((res) => {
          if (calcSeqRef.current === seq) {
            setPreview(res);
            setPreviewError(null);
          }
        })
        .catch((err) => {
          if (calcSeqRef.current === seq) {
            setPreviewError(
              err instanceof Error
                ? err.message
                : "Failed to calculate ascension materials."
            );
          }
        })
        .finally(() => {
          if (calcSeqRef.current === seq) {
            setPreviewLoading(false);
          }
        });
    }, 80);

    return () => {
      window.clearTimeout(timer);
    };
  }, [showBuildBuilder, buildDraft]);

  const activeTargetsByDomainId = useMemo(() => {
    return buildPlannerTargetsByDomainId(
      goals,
      builds,
      today?.open_domains ?? []
    );
  }, [goals, builds, today]);

  const filteredDomains = useMemo(() => {
    if (!today) return [];
    const items =
      domainFilter === "all"
        ? today.open_domains
        : today.open_domains.filter((d) => d.category === domainFilter);

    return [...items].sort((a, b) => {
      const aNeeded = activeTargetsByDomainId.has(a.id) ? 0 : 1;
      const bNeeded = activeTargetsByDomainId.has(b.id) ? 0 : 1;
      if (aNeeded !== bNeeded) return aNeeded - bNeeded;
      return a.domain_name.localeCompare(b.domain_name);
    });
  }, [today, domainFilter, activeTargetsByDomainId]);

  const handleSelectRosterCharacter = (
    char: RosterCharacter,
    mode: RosterPickerMode = pickerMode
  ) => {
    setSelectedCharacter(char);
    setBuildDraft(createBuildDraftFromCharacter(char, mode));
    setPreviewError(null);
  };

  const handlePickerModeChange = (nextMode: RosterPickerMode) => {
    setPickerMode(nextMode);
    if (selectedCharacter) {
      if (nextMode === "owned" && !selectedCharacter.owned) {
        setSelectedCharacter(null);
        setBuildDraft(null);
        setPreview(null);
      } else {
        setBuildDraft(createBuildDraftFromCharacter(selectedCharacter, nextMode));
      }
    }
  };

  const updateDraft = (updater: (prev: BuildDraft) => BuildDraft) => {
    setBuildDraft((prev) => (prev ? updater(prev) : null));
  };

  const handleSaveBuild = async (e: FormEvent) => {
    e.preventDefault();
    if (!buildDraft || !onCreateBuild) return;
    setSavingBuild(true);
    setPreviewError(null);
    try {
      await onCreateBuild({
        ...toCalculateRequest(buildDraft),
        is_prefarm: buildDraft.is_prefarm,
      });
      setShowBuildBuilder(false);
      setSelectedCharacter(null);
      setBuildDraft(null);
      setPreview(null);
    } catch (err) {
      setPreviewError(
        err instanceof Error ? err.message : "Failed to save character build."
      );
    } finally {
      setSavingBuild(false);
    }
  };

  const runBuildAction = async (
    buildId: number,
    action: () => Promise<void>
  ) => {
    setBusyBuildIds((prev) => ({ ...prev, [buildId]: true }));
    try {
      await action();
    } finally {
      setBusyBuildIds((prev) => ({ ...prev, [buildId]: false }));
    }
  };

  const handleUpdateMaterial = async (
    buildId: number,
    materialKey: string,
    nextOwned: number
  ) => {
    if (!onUpdateBuildMaterial) return;
    const busyKey = `${buildId}:${materialKey}`;
    setBusyMaterialKeys((prev) => ({ ...prev, [busyKey]: true }));
    try {
      await onUpdateBuildMaterial(buildId, materialKey, Math.max(0, nextOwned));
    } finally {
      setBusyMaterialKeys((prev) => ({ ...prev, [busyKey]: false }));
    }
  };

  // Legacy Goal handlers
  const handleGoalTypeChange = (nextType: GoalType) => {
    setGoalType(nextType);
    setSelectedCatalogKey("custom");
    setTargetName("");
    setMaterialName("");
    setDomainName("");
    setFormError(null);
  };

  const handleCatalogSelect = (key: string) => {
    setSelectedCatalogKey(key);
    setFormError(null);

    if (key === "custom") {
      setTargetName("");
      setMaterialName("");
      setDomainName("");
      return;
    }

    if (goalType === "character" && catalog) {
      const found = catalog.characters.find((c) => c.name === key);
      if (found) {
        setTargetName(found.name);
        setMaterialName(found.material_name);
        setDomainName(found.domain_name);
        setOpenDays(found.open_days);
      }
    } else if (goalType === "weapon" && catalog) {
      const found = catalog.weapons.find((w) => w.name === key);
      if (found) {
        setTargetName(found.name);
        setMaterialName(found.material_name);
        setDomainName(found.domain_name);
        setOpenDays(found.open_days);
      }
    }
  };

  const toggleDay = (day: DayOfWeek) => {
    setOpenDays((prev) =>
      prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day]
    );
  };

  const handleSubmitLegacyGoal = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);

    const trimmedTarget = targetName.trim();
    const trimmedMaterial = materialName.trim();
    const trimmedDomain = domainName.trim();

    if (!trimmedTarget || !trimmedMaterial || !trimmedDomain) {
      setFormError("Target, material, and domain names are required.");
      return;
    }
    if (openDays.length === 0) {
      setFormError("Select at least one open day.");
      return;
    }

    setSubmitting(true);
    try {
      await onCreateGoal({
        goal_type: goalType,
        target_name: trimmedTarget,
        material_name: trimmedMaterial,
        domain_name: trimmedDomain,
        open_days: openDays,
        current_count: 0,
        target_count: Math.max(1, targetCount),
        priority,
        notes: notes.trim(),
      });
      setSelectedCatalogKey("custom");
      setTargetName("");
      setMaterialName("");
      setDomainName("");
      setNotes("");
      setShowForm(false);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Failed to create farming goal."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const runGoalAction = async (goalId: number, action: () => Promise<void>) => {
    setBusyGoalIds((prev) => ({ ...prev, [goalId]: true }));
    try {
      await action();
    } finally {
      setBusyGoalIds((prev) => ({ ...prev, [goalId]: false }));
    }
  };

  const isGoalOpenToday = (goal: FarmingGoalResponse): boolean => {
    if (!today) return false;
    if (today.is_sunday_all_open) return true;
    return goal.open_days.includes(today.server_day);
  };

  const renderMaterialRow = (
    build: CharacterBuildResponse,
    item: MaterialRequirementItem
  ) => {
    const busyKey = `${build.id}:${item.key}`;
    const itemBusy = Boolean(busyMaterialKeys[busyKey]);
    const displayOwned =
      sliderDrafts[busyKey] !== undefined ? sliderDrafts[busyKey] : item.owned;
    const done = displayOwned >= item.required;
    const isActiveOverlay =
      item.map_material_key !== null &&
      activeMaterialOverlay?.material_key === item.map_material_key;
    const showSlider = item.required >= 15;
    const stepSize =
      item.required >= 100_000 ? 10_000 : item.required >= 500 ? 10 : 1;
    const isEditing = editingMaterialKey === busyKey;

    const commitSliderValue = (nextVal: number) => {
      setSliderDrafts((prev) => {
        if (!(busyKey in prev)) return prev;
        const copy = { ...prev };
        delete copy[busyKey];
        return copy;
      });
      const clamped = Math.max(0, Math.round(nextVal));
      if (clamped !== item.owned) {
        void handleUpdateMaterial(build.id, item.key, clamped);
      }
    };

    const commitInlineEdit = () => {
      const parsed = Number.parseInt(
        editingMaterialText.replace(/,/g, "").trim(),
        10
      );
      setEditingMaterialKey(null);
      if (!Number.isNaN(parsed) && parsed >= 0 && parsed !== item.owned) {
        void handleUpdateMaterial(build.id, item.key, parsed);
      }
    };

    return (
      <div
        key={item.key}
        className={`rounded-lg border px-2.5 py-1.5 text-[11px] space-y-1.5 ${
          done
            ? "bg-emerald-500/10 border-emerald-500/30"
            : "bg-[#0B101B]/80 border-[#1E293B]"
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <span
                className={`truncate font-medium ${
                  done ? "text-emerald-200" : "text-slate-200"
                }`}
              >
                {item.name}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0 tabular-nums">
            {item.map_material_key !== null && onShowMaterialOnMap && (
              <button
                type="button"
                onClick={() => void onShowMaterialOnMap(item.map_material_key!)}
                title={`Show ${item.name} spawn nodes on map`}
                className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold transition-colors ${
                  isActiveOverlay
                    ? "bg-[#D4AF37]/25 border-[#F0C75E] text-[#F0C75E]"
                    : "bg-[#161F30] hover:bg-[#1C263B] border-[#2D3B55] text-[#4CC2F1] hover:border-[#4CC2F1]/50"
                }`}
              >
                <MapPin className="w-2.5 h-2.5" />
                <span>Show on Map</span>
              </button>
            )}

            <button
              type="button"
              disabled={itemBusy || displayOwned <= 0}
              onClick={() =>
                void handleUpdateMaterial(
                  build.id,
                  item.key,
                  Math.max(0, item.owned - stepSize)
                )
              }
              aria-label={`Decrement ${item.name}`}
              title={stepSize > 1 ? `-${stepSize.toLocaleString()}` : "-1"}
              className="flex h-5 w-5 items-center justify-center rounded bg-[#161F30] border border-[#1E293B] text-slate-300 hover:border-[#D4AF37] disabled:opacity-40"
            >
              <Minus className="w-2.5 h-2.5" />
            </button>

            {isEditing ? (
              <input
                type="number"
                min={0}
                max={99_999_999}
                autoFocus
                value={editingMaterialText}
                onChange={(e) => setEditingMaterialText(e.target.value)}
                onBlur={commitInlineEdit}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    commitInlineEdit();
                  } else if (e.key === "Escape") {
                    setEditingMaterialKey(null);
                  }
                }}
                aria-label={`Set owned ${item.name}`}
                className="w-20 rounded bg-[#161F30] border border-[#D4AF37]/60 px-1.5 py-0.5 text-center text-[11px] font-semibold text-slate-100 outline-none tabular-nums"
              />
            ) : (
              <button
                type="button"
                disabled={itemBusy}
                onClick={() => {
                  setEditingMaterialKey(busyKey);
                  setEditingMaterialText(String(item.owned));
                }}
                title="Click to type exact amount"
                className={`min-w-[56px] rounded px-1 py-0.5 text-center font-semibold hover:bg-[#161F30] transition-colors ${
                  done ? "text-emerald-300" : "text-slate-200"
                }`}
              >
                {displayOwned.toLocaleString()}/{item.required.toLocaleString()}
              </button>
            )}

            <button
              type="button"
              disabled={itemBusy}
              onClick={() =>
                void handleUpdateMaterial(
                  build.id,
                  item.key,
                  item.owned + stepSize
                )
              }
              aria-label={`Increment ${item.name}`}
              title={stepSize > 1 ? `+${stepSize.toLocaleString()}` : "+1"}
              className="flex h-5 w-5 items-center justify-center rounded bg-[#161F30] border border-[#1E293B] text-slate-300 hover:border-[#D4AF37] disabled:opacity-40"
            >
              <Plus className="w-2.5 h-2.5" />
            </button>
          </div>
        </div>

        {showSlider && (
          <div className="flex items-center gap-2">
            <input
              type="range"
              min={0}
              max={item.required}
              step={stepSize}
              disabled={itemBusy}
              value={Math.min(item.required, displayOwned)}
              aria-label={`${item.name} progress slider`}
              onChange={(e) => {
                const val = Number(e.target.value);
                setSliderDrafts((prev) => ({ ...prev, [busyKey]: val }));
              }}
              onMouseUp={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              onTouchEnd={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              onKeyUp={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              className={`h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-[#161F30] ${
                done ? "accent-emerald-400" : "accent-[#D4AF37]"
              }`}
            />
            {!done && (
              <button
                type="button"
                disabled={itemBusy}
                onClick={() =>
                  void handleUpdateMaterial(build.id, item.key, item.required)
                }
                title={`Set ${item.name} to ${item.required.toLocaleString()}`}
                className="rounded border border-[#2D3B55] bg-[#161F30] hover:border-[#D4AF37]/60 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-slate-300 hover:text-[#F0C75E] transition-colors disabled:opacity-40"
              >
                Max
              </button>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-3">
      {/* Today's Open Domains */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
          <div className="flex items-center gap-2">
            <CalendarDays className="w-4 h-4 text-[#D4AF37]" />
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                Today&apos;s Open Domains
              </h3>
              <p className="text-[11px] text-slate-400">
                Server ({today?.server_timezone ?? "UTC+8"}) ·{" "}
                <span className="text-[#F0C75E] font-medium">
                  {today?.server_day ?? "Loading..."}
                </span>
              </p>
            </div>
          </div>

          {today?.is_sunday_all_open && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#D4AF37]/15 border border-[#D4AF37]/40 px-2.5 py-0.5 text-[10px] font-semibold text-[#F0C75E]">
              <Sparkles className="w-3 h-3" />
              Sunday — All Domains Open
            </span>
          )}
        </div>

        {/* Category filter */}
        <div className="flex items-center gap-1.5 mb-2.5">
          {(["all", "talent", "weapon"] as const).map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setDomainFilter(cat)}
              className={`px-2.5 py-1 rounded-md text-[11px] font-medium capitalize transition-colors ${
                domainFilter === cat
                  ? "bg-[#D4AF37]/20 text-[#F0C75E] border border-[#D4AF37]/40"
                  : "bg-[#111827] text-slate-400 border border-[#1E293B] hover:text-slate-200"
              }`}
            >
              {cat === "all" ? "All" : cat}
            </button>
          ))}
        </div>

        {loading && !today ? (
          <div className="h-24 rounded-lg bg-[#111827] animate-pulse" />
        ) : filteredDomains.length === 0 ? (
          <p className="text-xs text-slate-500 py-2">
            No matching domains available.
          </p>
        ) : (
          <div className="max-h-48 overflow-y-auto teyvat-scroll space-y-1.5 pr-1">
            {filteredDomains.map((dom) => {
              const neededFor = activeTargetsByDomainId.get(dom.id);
              const isHighlighted = Boolean(neededFor && neededFor.length > 0);
              return (
                <div
                  key={dom.id}
                  className={`rounded-lg px-3 py-2 border transition-colors ${
                    isHighlighted
                      ? "bg-[#1C263B] border-[#D4AF37]/50"
                      : "bg-[#111827] border-[#1E293B]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      {dom.category === "talent" ? (
                        <BookOpen className="w-3.5 h-3.5 shrink-0 text-[#4CC2F1]" />
                      ) : (
                        <Sword className="w-3.5 h-3.5 shrink-0 text-[#EF7938]" />
                      )}
                      <span className="truncate text-xs font-semibold text-slate-200">
                        {dom.series_name}
                      </span>
                    </div>
                    <span className="shrink-0 text-[10px] text-slate-400">
                      {dom.region}
                    </span>
                  </div>

                  <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-[11px]">
                    <span className="text-slate-400 truncate">
                      {dom.domain_name}
                    </span>
                    {isHighlighted && neededFor && (
                      <span className="rounded bg-[#D4AF37]/15 border border-[#D4AF37]/30 px-1.5 py-0.5 text-[10px] font-medium text-[#F0C75E]">
                        Goal: {neededFor.join(", ")}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Smart Character Ascension & Talent Planner (M4) */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5">
        <div className="flex items-center justify-between gap-2 mb-3">
          <div className="flex items-center gap-2 min-w-0">
            <UserPlus className="w-4 h-4 text-[#D4AF37] shrink-0" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 truncate">
              Character Build Planner
            </h3>
            <span className="rounded-full bg-[#111827] border border-[#1E293B] px-2 py-0.5 text-[10px] text-slate-400 tabular-nums shrink-0">
              {builds.filter((b) => !b.completed).length} active
            </span>
          </div>

          <button
            type="button"
            onClick={() => {
              setShowBuildBuilder((v) => !v);
              setPreviewError(null);
            }}
            className="inline-flex items-center gap-1 rounded-lg bg-[#D4AF37]/15 hover:bg-[#D4AF37]/25 border border-[#D4AF37]/40 px-2.5 py-1 text-[11px] font-semibold text-[#F0C75E] transition-colors shrink-0"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{showBuildBuilder ? "Close" : "Add Character"}</span>
          </button>
        </div>

        {/* Character Build Builder Form */}
        {showBuildBuilder && (
          <form
            onSubmit={handleSaveBuild}
            className="mb-3 rounded-xl bg-[#111827] border border-[#2D3B55] p-3 space-y-3"
          >
            {/* Owned vs Pre-Farm Toggle + Refresh */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-lg bg-[#0B101B] border border-[#1E293B] p-0.5">
                <button
                  type="button"
                  onClick={() => handlePickerModeChange("owned")}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    pickerMode === "owned"
                      ? "bg-[#D4AF37]/20 text-[#F0C75E] border border-[#D4AF37]/40"
                      : "text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  My Roster ({roster?.owned_count ?? 0})
                </button>
                <button
                  type="button"
                  onClick={() => handlePickerModeChange("prefarm")}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    pickerMode === "prefarm"
                      ? "bg-[#4CC2F1]/20 text-[#4CC2F1] border border-[#4CC2F1]/40"
                      : "text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  All / Pre-Farm ({roster?.total_count ?? 0})
                </button>
              </div>

              <div className="flex items-center gap-1.5">
                {roster &&
                  (roster.stale ||
                    roster.roster_source === "catalog_fallback") && (
                    <span
                      title={roster.error ?? "Using offline character catalog"}
                      className="rounded bg-amber-500/15 border border-amber-500/35 px-1.5 py-0.5 text-[10px] font-medium text-amber-300"
                    >
                      {roster.roster_source === "catalog_fallback"
                        ? "Catalog Fallback"
                        : "Stale Roster"}
                    </span>
                  )}

                {onRefreshRoster && (
                  <button
                    type="button"
                    disabled={rosterLoading}
                    onClick={() => void onRefreshRoster()}
                    title="Refresh HoYoLAB Character Roster"
                    aria-label="Refresh Roster"
                    className="inline-flex items-center gap-1 rounded-lg bg-[#161F30] hover:bg-[#1C263B] border border-[#1E293B] px-2 py-1 text-[10px] font-medium text-slate-300 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`w-3 h-3 ${rosterLoading ? "animate-spin text-[#F0C75E]" : ""}`}
                    />
                    <span>Refresh</span>
                  </button>
                )}
              </div>
            </div>

            {/* Search & Element Filters */}
            <div className="space-y-2">
              <div className="relative flex items-center">
                <Search className="pointer-events-none absolute left-2.5 w-3.5 h-3.5 text-slate-500" />
                <input
                  type="text"
                  value={rosterSearch}
                  onChange={(e) => setRosterSearch(e.target.value)}
                  placeholder="Search character, talent, specialty..."
                  aria-label="Search characters"
                  className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] pl-8 pr-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#D4AF37]"
                />
              </div>

              <div className="flex flex-wrap gap-1">
                {ELEMENT_FILTERS.map((el) => (
                  <button
                    key={el}
                    type="button"
                    onClick={() => setElementFilter(el)}
                    className={`rounded-md px-2 py-0.5 text-[10px] font-semibold border transition-colors ${
                      elementFilter === el
                        ? "bg-[#D4AF37]/20 border-[#D4AF37]/50 text-[#F0C75E]"
                        : "bg-[#161F30] border-[#1E293B] text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {el}
                  </button>
                ))}
              </div>
            </div>

            {/* Character Selection List */}
            {!roster ? (
              <div className="rounded-lg bg-[#161F30] border border-[#1E293B] p-3 text-center text-xs text-slate-400">
                {rosterLoading
                  ? "Loading character roster..."
                  : "Roster unavailable."}
              </div>
            ) : filteredRoster.length === 0 ? (
              <div className="rounded-lg bg-[#161F30] border border-dashed border-[#1E293B] p-3 text-center text-xs text-slate-400">
                {pickerMode === "owned" && roster.owned_count === 0
                  ? "No owned characters synced. Switch to All / Pre-Farm to plan any character."
                  : "No matching characters found."}
              </div>
            ) : (
              <div className="max-h-40 overflow-y-auto teyvat-scroll grid grid-cols-2 gap-1.5 pr-1">
                {filteredRoster.map((char) => {
                  const selected = selectedCharacter?.key === char.key;
                  return (
                    <button
                      key={char.key}
                      type="button"
                      onClick={() => handleSelectRosterCharacter(char)}
                      className={`flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-1.5 text-left transition-colors ${
                        selected
                          ? "bg-[#1C263B] border-[#F0C75E]"
                          : "bg-[#161F30] border-[#1E293B] hover:border-[#2D3B55]"
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-slate-100">
                          {char.name}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1">
                          <span
                            className={`rounded border px-1 py-0 text-[9px] font-semibold ${getElementBadgeClass(
                              char.element
                            )}`}
                          >
                            {char.element}
                          </span>
                          <span className="text-[10px] text-slate-400">
                            {char.rarity}★
                          </span>
                        </div>
                      </div>
                      <span
                        className={`shrink-0 text-[10px] font-semibold tabular-nums ${
                          char.owned ? "text-[#F0C75E]" : "text-slate-500"
                        }`}
                      >
                        {char.owned ? `Lv ${char.current_level}` : "Pre-Farm"}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Selected Character Level / Ascension / Talents + Live Preview */}
            {selectedCharacter && buildDraft && (
              <div className="rounded-lg bg-[#0B101B]/90 border border-[#1E293B] p-2.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-slate-100">
                      {selectedCharacter.name}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getElementBadgeClass(
                        selectedCharacter.element
                      )}`}
                    >
                      {selectedCharacter.element}
                    </span>
                    {buildDraft.is_prefarm && (
                      <span className="rounded bg-[#4CC2F1]/15 border border-[#4CC2F1]/35 px-1.5 py-0.5 text-[10px] font-semibold text-[#4CC2F1]">
                        Pre-Farm
                      </span>
                    )}
                  </div>
                  <span className="text-[10px] text-slate-400">
                    {selectedCharacter.talent_series} ·{" "}
                    {selectedCharacter.specialty_name}
                  </span>
                </div>

                {/* Level Controls + Ascension 80/80+ Toggle */}
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] text-slate-400 mb-0.5">
                      Current Level (1–90)
                    </label>
                    <div className="flex items-center gap-1.5">
                      <input
                        type="number"
                        min={1}
                        max={90}
                        aria-label="Current Level"
                        value={buildDraft.current_level}
                        onChange={(e) => {
                          const nextCur = clampInt(
                            Number(e.target.value),
                            1,
                            90
                          );
                          updateDraft((prev) => ({
                            ...prev,
                            current_level: nextCur,
                            current_ascended: isAscensionBoundary(nextCur)
                              ? prev.current_ascended
                              : false,
                            target_level: Math.max(prev.target_level, nextCur),
                          }));
                        }}
                        className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2 py-1 text-xs text-slate-100 tabular-nums focus:outline-none focus:border-[#D4AF37]"
                      />
                      {isAscensionBoundary(buildDraft.current_level) && (
                        <button
                          type="button"
                          aria-pressed={buildDraft.current_ascended}
                          onClick={() =>
                            updateDraft((prev) => ({
                              ...prev,
                              current_ascended: !prev.current_ascended,
                            }))
                          }
                          title="Toggle whether character has already ascended past this level cap"
                          className={`shrink-0 rounded-lg border px-2 py-1 text-[10px] font-bold tabular-nums transition-colors ${
                            buildDraft.current_ascended
                              ? "bg-emerald-500/20 border-emerald-400/60 text-emerald-300"
                              : "bg-[#D4AF37]/15 border-[#D4AF37]/50 text-[#F0C75E]"
                          }`}
                        >
                          {buildDraft.current_level === 80
                            ? buildDraft.current_ascended
                              ? "80+ (Ascended)"
                              : "80 / 80+"
                            : buildDraft.current_ascended
                              ? `${buildDraft.current_level}+`
                              : `${buildDraft.current_level} / ${buildDraft.current_level}+`}
                        </button>
                      )}
                    </div>
                  </div>

                  <div>
                    <label className="block text-[10px] text-slate-400 mb-0.5">
                      Target Level (1–90)
                    </label>
                    <input
                      type="number"
                      min={buildDraft.current_level}
                      max={90}
                      aria-label="Target Level"
                      value={buildDraft.target_level}
                      onChange={(e) => {
                        const nextTarget = clampInt(
                          Number(e.target.value),
                          buildDraft.current_level,
                          90
                        );
                        updateDraft((prev) => ({
                          ...prev,
                          target_level: nextTarget,
                        }));
                      }}
                      className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2 py-1 text-xs text-slate-100 tabular-nums focus:outline-none focus:border-[#D4AF37]"
                    />
                  </div>
                </div>

                {/* Talent Levels: Normal / Skill / Burst */}
                <div className="grid grid-cols-3 gap-2">
                  {(
                    [
                      {
                        label: "Normal",
                        curKey: "normal_current",
                        tgtKey: "normal_target",
                      },
                      {
                        label: "Skill",
                        curKey: "skill_current",
                        tgtKey: "skill_target",
                      },
                      {
                        label: "Burst",
                        curKey: "burst_current",
                        tgtKey: "burst_target",
                      },
                    ] as const
                  ).map((talent) => (
                    <div
                      key={talent.label}
                      className="rounded-lg bg-[#161F30] border border-[#1E293B] p-1.5"
                    >
                      <div className="text-[10px] font-semibold text-slate-400 mb-1">
                        {talent.label}
                      </div>
                      <div className="flex items-center gap-1">
                        <input
                          type="number"
                          min={1}
                          max={10}
                          aria-label={`${talent.label} current level`}
                          value={buildDraft[talent.curKey]}
                          onChange={(e) => {
                            const val = clampInt(Number(e.target.value), 1, 10);
                            updateDraft((prev) => ({
                              ...prev,
                              [talent.curKey]: val,
                              [talent.tgtKey]: Math.max(prev[talent.tgtKey], val),
                            }));
                          }}
                          className="w-full rounded bg-[#0B101B] border border-[#1E293B] px-1.5 py-0.5 text-[11px] text-slate-100 tabular-nums text-center focus:outline-none focus:border-[#D4AF37]"
                        />
                        <span className="text-[10px] text-slate-500">→</span>
                        <input
                          type="number"
                          min={buildDraft[talent.curKey]}
                          max={10}
                          aria-label={`${talent.label} target level`}
                          value={buildDraft[talent.tgtKey]}
                          onChange={(e) => {
                            const val = clampInt(
                              Number(e.target.value),
                              buildDraft[talent.curKey],
                              10
                            );
                            updateDraft((prev) => ({
                              ...prev,
                              [talent.tgtKey]: val,
                            }));
                          }}
                          className="w-full rounded bg-[#0B101B] border border-[#1E293B] px-1.5 py-0.5 text-[11px] text-slate-100 tabular-nums text-center focus:outline-none focus:border-[#D4AF37]"
                        />
                      </div>
                    </div>
                  ))}
                </div>

                {/* Live Calculation Preview */}
                {previewLoading && !preview ? (
                  <div className="h-12 rounded-lg bg-[#161F30] animate-pulse" />
                ) : preview ? (
                  <div className="rounded-lg bg-[#161F30] border border-[#1E293B] p-2 space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                        Required Materials Preview
                      </span>
                      <div className="flex items-center gap-1.5">
                        {preview.open_today && (
                          <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-300">
                            Open Today
                          </span>
                        )}
                        <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#D4AF37]/15 border border-[#D4AF37]/35 text-[#F0C75E] tabular-nums">
                          ~{preview.estimated_resin.toLocaleString()} Resin
                        </span>
                      </div>
                    </div>

                    {preview.core_materials.length === 0 ? (
                      <p className="text-[11px] text-slate-400">
                        No core ascension/talent materials needed for this range.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {preview.core_materials.map((mat) => (
                          <span
                            key={mat.key}
                            className="rounded bg-[#0B101B] border border-[#1E293B] px-1.5 py-0.5 text-[10px] text-slate-200 tabular-nums"
                          >
                            {mat.name}:{" "}
                            <strong className="text-[#F0C75E]">
                              {mat.required}
                            </strong>
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="text-[10px] text-slate-400 tabular-nums">
                      +{preview.extra_materials.length} extras (Gems, Mob Drops,{" "}
                      {preview.total_mora.toLocaleString()} Mora,{" "}
                      {preview.total_exp.toLocaleString()} EXP)
                    </div>
                  </div>
                ) : null}

                {previewError && (
                  <p className="text-[11px] text-rose-300">{previewError}</p>
                )}

                <button
                  type="submit"
                  disabled={savingBuild}
                  className="w-full rounded-lg bg-[#D4AF37] hover:bg-[#F0C75E] disabled:opacity-50 py-1.5 text-xs font-bold text-[#0B101B] transition-colors"
                >
                  {savingBuild ? "Saving Build..." : "Save Build"}
                </button>
              </div>
            )}
          </form>
        )}

        {/* Character Build Cards List */}
        {builds.length === 0 ? (
          <div className="rounded-lg bg-[#111827] border border-dashed border-[#1E293B] py-5 text-center text-xs text-slate-500">
            No character builds yet. Click &ldquo;Add Character&rdquo; to plan
            ascension &amp; talents.
          </div>
        ) : (
          <div className="space-y-2.5">
            {builds.map((build) => {
              const busy = Boolean(busyBuildIds[build.id]);
              const openToday = build.open_today && !build.completed;
              const extrasExpanded = Boolean(expandedExtraDrawers[build.id]);
              const levelLabel = `Lv ${formatLevelWithAscension(
                build.current_level,
                build.current_ascended
              )} → ${build.target_level}`;
              const talentLabel = `${build.normal_current}/${build.skill_current}/${build.burst_current} → ${build.normal_target}/${build.skill_target}/${build.burst_target}`;

              return (
                <div
                  key={build.id}
                  className={`rounded-xl border p-3 transition-colors ${
                    build.completed
                      ? "bg-[#111827]/60 border-[#1E293B] opacity-70"
                      : openToday
                        ? "bg-[#111827] border-[#D4AF37]/45"
                        : "bg-[#111827] border-[#1E293B]"
                  }`}
                >
                  {/* Card Header */}
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-2 min-w-0">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          onUpdateBuild &&
                          void runBuildAction(build.id, () =>
                            onUpdateBuild(build.id, {
                              completed: !build.completed,
                            })
                          )
                        }
                        title={
                          build.completed ? "Mark incomplete" : "Mark completed"
                        }
                        className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                          build.completed
                            ? "bg-emerald-500 border-emerald-400 text-[#0B101B]"
                            : "bg-[#161F30] border-[#2D3B55] hover:border-[#D4AF37]"
                        }`}
                      >
                        {build.completed && (
                          <Check className="w-3 h-3 stroke-[3]" />
                        )}
                      </button>

                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`text-xs font-bold ${
                              build.completed
                                ? "line-through text-slate-400"
                                : "text-slate-100"
                            }`}
                          >
                            {build.character_name}
                          </span>
                          <span
                            className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getElementBadgeClass(
                              build.element
                            )}`}
                          >
                            {build.element}
                          </span>
                          {build.is_prefarm && (
                            <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#4CC2F1]/15 border border-[#4CC2F1]/35 text-[#4CC2F1]">
                              Pre-Farm
                            </span>
                          )}
                          {openToday && (
                            <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-300">
                              Open Today
                            </span>
                          )}
                          <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#D4AF37]/15 border border-[#D4AF37]/35 text-[#F0C75E] tabular-nums">
                            ~{build.estimated_resin.toLocaleString()} Resin
                          </span>
                        </div>

                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-400 tabular-nums">
                          <span>{levelLabel}</span>
                          <span className="text-slate-600">·</span>
                          <span>Talents {talentLabel}</span>
                          <span className="text-slate-600">·</span>
                          <span className="truncate">{build.talent_series}</span>
                        </div>
                      </div>
                    </div>

                    {onDeleteBuild && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void runBuildAction(build.id, () =>
                            onDeleteBuild(build.id)
                          )
                        }
                        aria-label={`Delete ${build.character_name} build`}
                        className="shrink-0 rounded p-1 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Core Farmables (Always Visible) */}
                  <div className="mt-2.5 space-y-1.5">
                    {build.core_materials.map((item) =>
                      renderMaterialRow(build, item)
                    )}
                  </div>

                  {/* Collapsible Extras Drawer */}
                  {build.extra_materials.length > 0 && (
                    <div className="mt-2.5 pt-2 border-t border-[#1E293B]">
                      <button
                        type="button"
                        aria-expanded={extrasExpanded}
                        onClick={() =>
                          setExpandedExtraDrawers((prev) => ({
                            ...prev,
                            [build.id]: !prev[build.id],
                          }))
                        }
                        className="flex w-full items-center justify-between rounded-lg bg-[#161F30]/70 hover:bg-[#161F30] px-2.5 py-1.5 text-[11px] font-semibold text-slate-300 transition-colors"
                      >
                        <span className="flex items-center gap-1.5">
                          {extrasExpanded ? (
                            <ChevronDown className="w-3.5 h-3.5 text-[#D4AF37]" />
                          ) : (
                            <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
                          )}
                          <span>Gems, Mob Drops, Mora &amp; EXP</span>
                        </span>
                        <span className="text-[10px] text-slate-400 tabular-nums">
                          {build.extra_materials.length} items
                        </span>
                      </button>

                      {extrasExpanded && (
                        <div className="mt-2 space-y-1.5">
                          {build.extra_materials.map((item) =>
                            renderMaterialRow(build, item)
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Collapsible Legacy Quick Weapon & Custom Goals (M1 compatibility) */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            aria-expanded={showLegacyGoalsSection}
            onClick={() => setShowLegacyGoalsSection((v) => !v)}
            className="flex items-center gap-2 text-left min-w-0"
          >
            {showLegacyGoalsSection ? (
              <ChevronDown className="w-4 h-4 text-[#D4AF37] shrink-0" />
            ) : (
              <ChevronRight className="w-4 h-4 text-slate-400 shrink-0" />
            )}
            <Target className="w-4 h-4 text-[#D4AF37] shrink-0" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200 truncate">
              Quick Weapon &amp; Custom Goals
            </h3>
            <span className="rounded-full bg-[#111827] border border-[#1E293B] px-2 py-0.5 text-[10px] text-slate-400 tabular-nums shrink-0">
              {goals.filter((g) => !g.completed).length} active
            </span>
          </button>

          {showLegacyGoalsSection && (
            <button
              type="button"
              onClick={() => {
                setShowForm((v) => !v);
                setFormError(null);
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-[#D4AF37]/15 hover:bg-[#D4AF37]/25 border border-[#D4AF37]/40 px-2.5 py-1 text-[11px] font-semibold text-[#F0C75E] transition-colors shrink-0"
            >
              <Plus className="w-3.5 h-3.5" />
              {showForm ? "Close" : "Add Goal"}
            </button>
          )}
        </div>

        {showLegacyGoalsSection && (
          <div className="mt-3">
            {showForm && (
              <form
                onSubmit={handleSubmitLegacyGoal}
                className="mb-3 rounded-xl bg-[#111827] border border-[#2D3B55] p-3 space-y-2.5"
              >
                {/* Goal type toggle */}
                <div className="grid grid-cols-2 gap-1.5">
                  {(["character", "weapon"] as const).map((type) => (
                    <button
                      key={type}
                      type="button"
                      onClick={() => handleGoalTypeChange(type)}
                      className={`py-1.5 rounded-lg text-xs font-semibold capitalize border transition-colors ${
                        goalType === type
                          ? "bg-[#D4AF37]/20 border-[#D4AF37]/50 text-[#F0C75E]"
                          : "bg-[#161F30] border-[#1E293B] text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {type}
                    </button>
                  ))}
                </div>

                {/* Catalog Picker */}
                <div>
                  <label className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
                    Catalog Preset (or Custom)
                  </label>
                  <select
                    value={selectedCatalogKey}
                    onChange={(e) => handleCatalogSelect(e.target.value)}
                    className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-[#D4AF37]"
                  >
                    <option value="custom">Custom Entry...</option>
                    {goalType === "character"
                      ? catalog?.characters.map((c) => (
                          <option key={c.name} value={c.name}>
                            {c.name} ({c.element}) — {c.material_name}
                          </option>
                        ))
                      : catalog?.weapons.map((w) => (
                          <option key={w.name} value={w.name}>
                            {w.name} ({w.rarity}★) — {w.material_name}
                          </option>
                        ))}
                  </select>
                </div>

                {/* Target / Material / Domain */}
                <div className="grid grid-cols-1 gap-2">
                  <input
                    type="text"
                    placeholder={
                      goalType === "character"
                        ? "Character name (e.g., Furina)"
                        : "Weapon name (e.g., Mistsplitter Reforged)"
                    }
                    value={targetName}
                    onChange={(e) => setTargetName(e.target.value)}
                    maxLength={120}
                    className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#D4AF37]"
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="text"
                      placeholder="Material (e.g., Justice)"
                      value={materialName}
                      onChange={(e) => setMaterialName(e.target.value)}
                      maxLength={120}
                      className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#D4AF37]"
                    />
                    <input
                      type="text"
                      placeholder="Domain name"
                      value={domainName}
                      onChange={(e) => setDomainName(e.target.value)}
                      maxLength={120}
                      className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#D4AF37]"
                    />
                  </div>
                </div>

                {/* Open Days */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                      Open Days
                    </span>
                    <div className="flex gap-1">
                      {SCHEDULE_PRESETS.map((preset) => (
                        <button
                          key={preset.label}
                          type="button"
                          onClick={() => setOpenDays(preset.days)}
                          className="rounded bg-[#161F30] border border-[#1E293B] px-1.5 py-0.5 text-[10px] text-slate-400 hover:text-[#F0C75E]"
                        >
                          {preset.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="grid grid-cols-7 gap-1">
                    {ALL_DAYS.map((day) => {
                      const active = openDays.includes(day);
                      return (
                        <button
                          key={day}
                          type="button"
                          onClick={() => toggleDay(day)}
                          className={`py-1 rounded text-[10px] font-medium border transition-colors ${
                            active
                              ? "bg-[#D4AF37]/20 border-[#D4AF37]/50 text-[#F0C75E]"
                              : "bg-[#161F30] border-[#1E293B] text-slate-500"
                          }`}
                        >
                          {SHORT_DAY[day]}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Target count, priority, notes */}
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] text-slate-400 mb-0.5">
                      Target Count
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={999}
                      value={targetCount}
                      onChange={(e) =>
                        setTargetCount(Math.max(1, Number(e.target.value) || 1))
                      }
                      className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1 text-xs text-slate-200 tabular-nums focus:outline-none focus:border-[#D4AF37]"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-slate-400 mb-0.5">
                      Priority (1–5)
                    </label>
                    <select
                      value={priority}
                      onChange={(e) => setPriority(Number(e.target.value))}
                      className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1 text-xs text-slate-200 tabular-nums focus:outline-none focus:border-[#D4AF37]"
                    >
                      {[5, 4, 3, 2, 1].map((p) => (
                        <option key={p} value={p}>
                          P{p} {p === 5 ? "(Highest)" : p === 1 ? "(Low)" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <input
                  type="text"
                  placeholder="Optional notes (e.g., Crown Burst to 10)"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  maxLength={500}
                  className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#D4AF37]"
                />

                {formError && (
                  <p className="text-[11px] text-rose-300">{formError}</p>
                )}

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full rounded-lg bg-[#D4AF37] hover:bg-[#F0C75E] disabled:opacity-50 py-1.5 text-xs font-bold text-[#0B101B] transition-colors"
                >
                  {submitting ? "Saving..." : "Save Farming Goal"}
                </button>
              </form>
            )}

            {/* Goals List */}
            {goals.length === 0 ? (
              <div className="rounded-lg bg-[#111827] border border-dashed border-[#1E293B] py-4 text-center text-xs text-slate-500">
                No weapon or custom quick goals yet.
              </div>
            ) : (
              <div className="space-y-2">
                {goals.map((goal) => {
                  const openToday = !goal.completed && isGoalOpenToday(goal);
                  const busy = Boolean(busyGoalIds[goal.id]);
                  const pct = Math.min(
                    100,
                    Math.round(
                      (goal.current_count / Math.max(1, goal.target_count)) *
                        100
                    )
                  );

                  return (
                    <div
                      key={goal.id}
                      className={`rounded-lg border p-3 transition-colors ${
                        goal.completed
                          ? "bg-[#111827]/60 border-[#1E293B] opacity-70"
                          : openToday
                            ? "bg-[#111827] border-[#D4AF37]/45"
                            : "bg-[#111827] border-[#1E293B]"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-start gap-2 min-w-0">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runGoalAction(goal.id, () =>
                                onUpdateGoal(goal.id, {
                                  completed: !goal.completed,
                                })
                              )
                            }
                            title={
                              goal.completed
                                ? "Mark incomplete"
                                : "Mark completed"
                            }
                            className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                              goal.completed
                                ? "bg-emerald-500 border-emerald-400 text-[#0B101B]"
                                : "bg-[#161F30] border-[#2D3B55] hover:border-[#D4AF37]"
                            }`}
                          >
                            {goal.completed && (
                              <Check className="w-3 h-3 stroke-[3]" />
                            )}
                          </button>

                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`text-xs font-semibold ${
                                  goal.completed
                                    ? "line-through text-slate-400"
                                    : "text-slate-100"
                                }`}
                              >
                                {goal.target_name}
                              </span>
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase bg-[#161F30] border border-[#1E293B] text-slate-400">
                                {goal.goal_type}
                              </span>
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-[#161F30] border border-[#1E293B] text-slate-400 tabular-nums">
                                P{goal.priority}
                              </span>
                              {openToday && (
                                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-300">
                                  Open Today
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 text-[11px] text-slate-400">
                              {goal.material_name} · {goal.domain_name}
                            </div>
                            <div className="mt-0.5 text-[10px] text-slate-500">
                              Days:{" "}
                              {goal.open_days
                                .map((d) => SHORT_DAY[d])
                                .join(", ")}
                            </div>
                            {goal.notes && (
                              <p className="mt-1 text-[11px] italic text-slate-400">
                                {goal.notes}
                              </p>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void runGoalAction(goal.id, () =>
                              onDeleteGoal(goal.id)
                            )
                          }
                          aria-label={`Delete ${goal.target_name} goal`}
                          className="shrink-0 rounded p-1 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>

                      {/* Progress & +/- controls */}
                      <div className="mt-2.5 flex items-center gap-2">
                        <div className="flex-1 h-1.5 overflow-hidden rounded-full bg-[#0B101B]">
                          <div
                            className={`h-full rounded-full transition-all ${
                              goal.completed ? "bg-emerald-400" : "bg-[#D4AF37]"
                            }`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <div className="flex items-center gap-1 shrink-0 tabular-nums">
                          <button
                            type="button"
                            disabled={busy || goal.current_count <= 0}
                            onClick={() =>
                              void runGoalAction(goal.id, () =>
                                onUpdateGoal(goal.id, {
                                  current_count: Math.max(
                                    0,
                                    goal.current_count - 1
                                  ),
                                })
                              )
                            }
                            aria-label="Decrement goal count"
                            className="flex h-5 w-5 items-center justify-center rounded bg-[#161F30] border border-[#1E293B] text-slate-300 hover:border-[#D4AF37] disabled:opacity-40"
                          >
                            <Minus className="w-3 h-3" />
                          </button>
                          <span className="min-w-[44px] text-center text-[11px] font-semibold text-slate-200">
                            {goal.current_count}/{goal.target_count}
                          </span>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runGoalAction(goal.id, () =>
                                onUpdateGoal(goal.id, {
                                  current_count: goal.current_count + 1,
                                })
                              )
                            }
                            aria-label="Increment goal count"
                            className="flex h-5 w-5 items-center justify-center rounded bg-[#161F30] border border-[#1E293B] text-slate-300 hover:border-[#D4AF37] disabled:opacity-40"
                          >
                            <Plus className="w-3 h-3" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
