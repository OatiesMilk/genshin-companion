import { useMemo, useState, type FormEvent } from "react";
import {
  BookOpen,
  CalendarDays,
  Check,
  Minus,
  Plus,
  Sparkles,
  Sword,
  Target,
  Trash2,
} from "lucide-react";
import { buildGoalsByDomainId } from "../lib/plannerMatch";
import type {
  DayOfWeek,
  DomainCategory,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  GoalType,
  PlannerCatalogResponse,
  PlannerTodayResponse,
} from "../types/api";

interface PlannerPanelProps {
  today: PlannerTodayResponse | null;
  catalog: PlannerCatalogResponse | null;
  goals: FarmingGoalResponse[];
  loading: boolean;
  onCreateGoal: (payload: FarmingGoalCreate) => Promise<void>;
  onUpdateGoal: (goalId: number, payload: FarmingGoalUpdate) => Promise<void>;
  onDeleteGoal: (goalId: number) => Promise<void>;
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

export function PlannerPanel({
  today,
  catalog,
  goals,
  loading,
  onCreateGoal,
  onUpdateGoal,
  onDeleteGoal,
}: PlannerPanelProps) {
  const [domainFilter, setDomainFilter] = useState<DomainFilter>("all");
  const [showForm, setShowForm] = useState(false);

  // Goal picker form state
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

  const activeGoalsByDomainId = useMemo(() => {
    return buildGoalsByDomainId(goals, today?.open_domains ?? []);
  }, [goals, today]);

  const filteredDomains = useMemo(() => {
    if (!today) return [];
    const items =
      domainFilter === "all"
        ? today.open_domains
        : today.open_domains.filter((d) => d.category === domainFilter);

    // Put domain series matching active goals first
    return [...items].sort((a, b) => {
      const aNeeded = activeGoalsByDomainId.has(a.id) ? 0 : 1;
      const bNeeded = activeGoalsByDomainId.has(b.id) ? 0 : 1;
      if (aNeeded !== bNeeded) return aNeeded - bNeeded;
      return a.domain_name.localeCompare(b.domain_name);
    });
  }, [today, domainFilter, activeGoalsByDomainId]);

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

  const handleSubmit = async (e: FormEvent) => {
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
          <div className="max-h-52 overflow-y-auto teyvat-scroll space-y-1.5 pr-1">
            {filteredDomains.map((dom) => {
              const neededFor = activeGoalsByDomainId.get(dom.id);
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

      {/* Farming Goals CRUD */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5">
        <div className="flex items-center justify-between gap-2 mb-3">
          <div className="flex items-center gap-2">
            <Target className="w-4 h-4 text-[#D4AF37]" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Farming Goals
            </h3>
            <span className="rounded-full bg-[#111827] border border-[#1E293B] px-2 py-0.5 text-[10px] text-slate-400 tabular-nums">
              {goals.filter((g) => !g.completed).length} active
            </span>
          </div>

          <button
            type="button"
            onClick={() => {
              setShowForm((v) => !v);
              setFormError(null);
            }}
            className="inline-flex items-center gap-1 rounded-lg bg-[#D4AF37]/15 hover:bg-[#D4AF37]/25 border border-[#D4AF37]/40 px-2.5 py-1 text-[11px] font-semibold text-[#F0C75E] transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            {showForm ? "Close" : "Add Goal"}
          </button>
        </div>

        {showForm && (
          <form
            onSubmit={handleSubmit}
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
          <div className="rounded-lg bg-[#111827] border border-dashed border-[#1E293B] py-5 text-center text-xs text-slate-500">
            No farming goals yet. Add a character or weapon goal above.
          </div>
        ) : (
          <div className="space-y-2">
            {goals.map((goal) => {
              const openToday = !goal.completed && isGoalOpenToday(goal);
              const busy = Boolean(busyGoalIds[goal.id]);
              const pct = Math.min(
                100,
                Math.round(
                  (goal.current_count / Math.max(1, goal.target_count)) * 100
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
                          runGoalAction(goal.id, () =>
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
                        {goal.completed && <Check className="w-3 h-3 stroke-[3]" />}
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
                          Days: {goal.open_days.map((d) => SHORT_DAY[d]).join(", ")}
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
                        runGoalAction(goal.id, () => onDeleteGoal(goal.id))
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
                          runGoalAction(goal.id, () =>
                            onUpdateGoal(goal.id, {
                              current_count: Math.max(0, goal.current_count - 1),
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
                          runGoalAction(goal.id, () =>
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
    </div>
  );
}
