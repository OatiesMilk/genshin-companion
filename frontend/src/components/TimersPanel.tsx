import { useState, type FormEvent } from "react";
import {
  ChevronDown,
  Clock,
  Flower2,
  Plus,
  RotateCcw,
  Skull,
  Sparkles,
  Timer,
  Trash2,
} from "lucide-react";
import type {
  NotesResponse,
  PlannerTodayResponse,
  TimerCreate,
  TimerPreset,
  TimerResponse,
} from "../types/api";
import {
  formatGroupedNodeCount,
  isGroupedMaterialTimer,
} from "../lib/m4Helpers";
import {
  formatDurationDHMS,
  formatHMS,
  getRemainingSecondsToIso,
  interpolateRemainingSeconds,
} from "../lib/resin";

interface TimersPanelProps {
  notes: NotesResponse | null;
  today: PlannerTodayResponse | null;
  timers: TimerResponse[];
  presets: TimerPreset[];
  nowMs: number;
  onCreateTimer: (payload: TimerCreate) => Promise<void>;
  onDeleteTimer: (timerId: number) => Promise<void>;
}

const CATEGORY_META: Record<
  TimerResponse["category"],
  { label: string; badgeClass: string }
> = {
  local_specialty: {
    label: "48h Specialty",
    badgeClass: "bg-ui-inset border-ui-subtle text-ui-secondary",
  },
  world_boss: {
    label: "3m Boss",
    badgeClass: "bg-ui-inset border-ui-subtle text-ui-secondary",
  },
  custom: {
    label: "Custom",
    badgeClass: "bg-ui-inset border-ui-subtle text-ui-secondary",
  },
};

export function TimersPanel({
  notes,
  today,
  timers,
  presets,
  nowMs,
  onCreateTimer,
  onDeleteTimer,
}: TimersPanelProps) {
  const [selectedPresetId, setSelectedPresetId] = useState<string>("");
  const [showCustomForm, setShowCustomForm] = useState(false);
  const [customLabel, setCustomLabel] = useState("");
  const [customMinutes, setCustomMinutes] = useState<number>(30);
  const [customSeconds, setCustomSeconds] = useState<number>(0);
  const [busy, setBusy] = useState(false);
  const [deletingIds, setDeletingIds] = useState<Record<number, boolean>>({});
  const [error, setError] = useState<string | null>(null);

  const dailyResetRemaining = today
    ? getRemainingSecondsToIso(today.next_daily_reset_at, nowMs)
    : null;
  const weeklyResetRemaining = today
    ? getRemainingSecondsToIso(today.next_weekly_reset_at, nowMs)
    : null;

  const transformerRemaining = notes
    ? notes.parametric_transformer_ready
      ? 0
      : interpolateRemainingSeconds(
          notes.parametric_transformer_recovery_seconds,
          notes.fetched_at,
          nowMs
        )
    : null;
  const transformerReady =
    notes?.parametric_transformer_ready || transformerRemaining === 0;

  const startTimer = async (payload: TimerCreate) => {
    setError(null);
    setBusy(true);
    try {
      await onCreateTimer(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start timer.");
    } finally {
      setBusy(false);
    }
  };

  const handleStartPreset = async () => {
    const preset = presets.find((p) => p.id === selectedPresetId) ?? presets[0];
    if (!preset) return;
    await startTimer({
      label: preset.label,
      category: preset.category,
      duration_seconds: preset.duration_seconds,
    });
  };

  const handleCustomSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const trimmed = customLabel.trim();
    const totalSeconds =
      Math.max(0, Math.floor(customMinutes)) * 60 +
      Math.max(0, Math.floor(customSeconds));

    if (!trimmed) {
      setError("Enter a label for the custom timer.");
      return;
    }
    if (totalSeconds < 1 || totalSeconds > 604800) {
      setError("Custom duration must be between 1 second and 7 days.");
      return;
    }

    await startTimer({
      label: trimmed,
      category: "custom",
      duration_seconds: totalSeconds,
    });
    setCustomLabel("");
    setShowCustomForm(false);
  };

  const handleDelete = async (timerId: number) => {
    setDeletingIds((prev) => ({ ...prev, [timerId]: true }));
    try {
      await onDeleteTimer(timerId);
    } finally {
      setDeletingIds((prev) => ({ ...prev, [timerId]: false }));
    }
  };

  return (
    <div className="space-y-3">
      {/* Server & Transformer Countdowns (Hairline-Divided Single Card) */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
        <div className="flex items-center justify-between px-3.5 py-2.5 border-b border-ui-subtle">
          <div className="flex items-center gap-2">
            <RotateCcw className="w-4 h-4 text-ui-muted" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ui-primary">
              Server &amp; Reset Countdowns
            </h3>
          </div>
          <span className="text-[10px] font-medium text-ui-muted">
            {today?.server_timezone ?? "UTC+8"}
          </span>
        </div>

        <div className="divide-y divide-ui-subtle">
          <div className="flex items-center justify-between px-3.5 py-2.5">
            <div>
              <div className="text-xs font-semibold text-ui-primary">
                Daily Server Reset
              </div>
              <div className="text-[10px] text-ui-muted">
                04:00 {today?.server_timezone ?? "UTC+8"} · {today?.server_day ?? "—"}
              </div>
            </div>
            <div className="text-sm font-semibold text-ui-primary tabular-nums">
              {dailyResetRemaining !== null
                ? formatHMS(dailyResetRemaining)
                : "--:--:--"}
            </div>
          </div>

          <div className="flex items-center justify-between px-3.5 py-2.5">
            <div>
              <div className="text-xs font-semibold text-ui-primary">
                Weekly Reset
              </div>
              <div className="text-[10px] text-ui-muted">
                Monday 04:00 {today?.server_timezone ?? "UTC+8"}
              </div>
            </div>
            <div className="text-sm font-semibold text-ui-primary tabular-nums">
              {weeklyResetRemaining !== null
                ? formatDurationDHMS(weeklyResetRemaining)
                : "--:--:--"}
            </div>
          </div>

          <div className="flex items-center justify-between px-3.5 py-2.5">
            <div className="flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 text-ui-muted" />
              <div>
                <div className="text-xs font-semibold text-ui-primary">
                  Parametric Transformer
                </div>
                <div className="text-[10px] text-ui-muted">
                  7-day gadget cooldown
                </div>
              </div>
            </div>
            <div className="tabular-nums">
              {transformerRemaining === null ? (
                <span className="text-sm font-semibold text-ui-muted">--</span>
              ) : transformerReady ? (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-ui-inset border border-ui-subtle px-2.5 py-0.5 text-xs font-semibold text-ui-primary">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  Ready
                </span>
              ) : (
                <span className="text-sm font-semibold text-ui-primary">
                  {formatDurationDHMS(transformerRemaining)}
                </span>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Respawn Timers (SQLite Persisted) */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
        <div className="flex items-center justify-between px-3.5 py-2.5 border-b border-ui-subtle">
          <div className="flex items-center gap-2">
            <Timer className="w-4 h-4 text-ui-muted" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ui-primary">
              Respawn Timers
            </h3>
            <span className="rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-[10px] font-semibold text-ui-secondary tabular-nums">
              {timers.length}
            </span>
          </div>

          <button
            type="button"
            onClick={() => setShowCustomForm((prev) => !prev)}
            aria-expanded={showCustomForm}
            className="inline-flex items-center gap-1 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-2 py-1 text-[10px] font-semibold text-ui-secondary hover:text-ui-primary transition-colors duration-150"
          >
            <Plus className="w-3 h-3" />
            <span>Custom</span>
            <ChevronDown
              className={`w-3 h-3 transition-transform duration-150 ${
                showCustomForm ? "rotate-180" : ""
              }`}
            />
          </button>
        </div>

        {/* Quick-Start & Preset Controls */}
        <div className="p-3.5 space-y-2.5 border-b border-ui-subtle">
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                startTimer({
                  label: "Local Specialty (48h)",
                  category: "local_specialty",
                  duration_seconds: 172800,
                })
              }
              className="flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-2.5 py-2 text-xs font-medium text-ui-primary disabled:opacity-50 transition-colors duration-150"
            >
              <Flower2 className="w-3.5 h-3.5 text-ui-secondary" />
              <span>48h Specialty</span>
            </button>

            <button
              type="button"
              disabled={busy}
              onClick={() =>
                startTimer({
                  label: "World Boss (3m)",
                  category: "world_boss",
                  duration_seconds: 180,
                })
              }
              className="flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-2.5 py-2 text-xs font-medium text-ui-primary disabled:opacity-50 transition-colors duration-150"
            >
              <Skull className="w-3.5 h-3.5 text-ui-secondary" />
              <span>3m World Boss</span>
            </button>
          </div>

          {presets.length > 0 && (
            <div className="flex items-center gap-2">
              <select
                value={selectedPresetId || presets[0]?.id || ""}
                onChange={(e) => setSelectedPresetId(e.target.value)}
                className="flex-1 min-w-0 rounded-lg bg-ui-inset border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary focus:outline-none focus:border-ui-gold"
              >
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label} ({p.region} ·{" "}
                    {p.category === "local_specialty" ? "48h" : "3m"})
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={busy}
                onClick={handleStartPreset}
                className="shrink-0 inline-flex items-center gap-1 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-3 py-1.5 text-xs font-semibold text-ui-gold-ink disabled:opacity-50 transition-colors duration-150"
              >
                <Plus className="w-3.5 h-3.5" />
                Start
              </button>
            </div>
          )}

          {/* Collapsible Custom Timer Form */}
          {showCustomForm && (
            <form
              onSubmit={handleCustomSubmit}
              className="rounded-lg bg-ui-inset border border-ui-subtle p-2.5 space-y-2"
            >
              <input
                type="text"
                placeholder="Label (e.g., Crystal Chunk Route)"
                value={customLabel}
                onChange={(e) => setCustomLabel(e.target.value)}
                maxLength={120}
                className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-ui-gold"
              />
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-1 flex-1">
                  <input
                    type="number"
                    min={0}
                    max={10080}
                    value={customMinutes}
                    onChange={(e) =>
                      setCustomMinutes(Math.max(0, Number(e.target.value) || 0))
                    }
                    aria-label="Custom timer minutes"
                    className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-ui-gold"
                  />
                  <span className="text-[11px] text-ui-muted">m</span>
                </div>
                <div className="flex items-center gap-1 flex-1">
                  <input
                    type="number"
                    min={0}
                    max={59}
                    value={customSeconds}
                    onChange={(e) =>
                      setCustomSeconds(
                        Math.min(59, Math.max(0, Number(e.target.value) || 0))
                      )
                    }
                    aria-label="Custom timer seconds"
                    className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-ui-gold"
                  />
                  <span className="text-[11px] text-ui-muted">s</span>
                </div>
                <button
                  type="submit"
                  disabled={busy}
                  className="shrink-0 rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 px-3 py-1 text-xs font-bold text-ui-gold-ink transition-colors duration-150"
                >
                  Add
                </button>
              </div>
            </form>
          )}

          {error && <p className="text-[11px] text-rose-500 dark:text-rose-300">{error}</p>}
        </div>

        {/* Live list of persisted timers */}
        {timers.length === 0 ? (
          <div className="py-5 text-center text-xs text-ui-muted">
            No active respawn timers. Use a quick-start button above.
          </div>
        ) : (
          <div className="divide-y divide-ui-subtle">
            {timers.map((timer) => {
              const remaining = getRemainingSecondsToIso(
                timer.expires_at,
                nowMs
              );
              const expired = remaining === 0;
              const meta = CATEGORY_META[timer.category];
              const isDeleting = Boolean(deletingIds[timer.id]);

              return (
                <div
                  key={timer.id}
                  className="flex items-center justify-between gap-2 px-3.5 py-2.5 hover:bg-ui-hover/50 transition-colors duration-150"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <Clock className="w-3.5 h-3.5 shrink-0 text-ui-muted" />
                      <span className="truncate text-xs font-semibold text-ui-primary">
                        {timer.label}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${meta.badgeClass}`}
                      >
                        {meta.label}
                      </span>
                      {isGroupedMaterialTimer(timer) && (
                        <span className="rounded border border-ui-subtle bg-ui-inset px-1.5 py-0.5 text-[10px] font-medium text-ui-secondary tabular-nums">
                          {formatGroupedNodeCount(timer.harvested_count)}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 tabular-nums">
                    {expired ? (
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-ui-inset border border-ui-subtle px-2.5 py-0.5 text-xs font-semibold text-ui-primary">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                        Ready
                      </span>
                    ) : (
                      <span className="text-xs font-bold text-ui-primary">
                        {formatDurationDHMS(remaining)}
                      </span>
                    )}

                    <button
                      type="button"
                      disabled={isDeleting}
                      onClick={() => handleDelete(timer.id)}
                      aria-label={`Delete timer ${timer.label}`}
                      className="rounded p-1 text-ui-muted hover:text-rose-500 hover:bg-rose-500/10 transition-colors duration-150"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
