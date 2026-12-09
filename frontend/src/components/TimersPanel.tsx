import { useState, type FormEvent } from "react";
import {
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
    badgeClass: "bg-[#A5C83B]/15 border-[#A5C83B]/35 text-[#A5C83B]",
  },
  world_boss: {
    label: "3m Boss",
    badgeClass: "bg-[#EF7938]/15 border-[#EF7938]/35 text-[#EF7938]",
  },
  custom: {
    label: "Custom",
    badgeClass: "bg-[#4CC2F1]/15 border-[#4CC2F1]/35 text-[#4CC2F1]",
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
      {/* Server & Transformer Countdowns */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5 space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <RotateCcw className="w-4 h-4 text-[#D4AF37]" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Server &amp; Reset Countdowns
            </h3>
          </div>
          <span className="text-[10px] font-medium text-slate-400">
            Server ({today?.server_timezone ?? "UTC+8"})
          </span>
        </div>

        <div className="grid grid-cols-1 gap-2">
          <div className="flex items-center justify-between rounded-lg bg-[#111827] border border-[#1E293B] px-3 py-2.5">
            <div>
              <div className="text-xs font-semibold text-slate-200">
                Daily Server Reset
              </div>
              <div className="text-[10px] text-slate-400">
                04:00 {today?.server_timezone ?? "UTC+8"} · {today?.server_day ?? "—"}
              </div>
            </div>
            <div className="text-sm font-bold text-[#F0C75E] tabular-nums">
              {dailyResetRemaining !== null
                ? formatHMS(dailyResetRemaining)
                : "--:--:--"}
            </div>
          </div>

          <div className="flex items-center justify-between rounded-lg bg-[#111827] border border-[#1E293B] px-3 py-2.5">
            <div>
              <div className="text-xs font-semibold text-slate-200">
                Weekly Reset
              </div>
              <div className="text-[10px] text-slate-400">
                Monday 04:00 {today?.server_timezone ?? "UTC+8"}
              </div>
            </div>
            <div className="text-sm font-bold text-[#4CC2F1] tabular-nums">
              {weeklyResetRemaining !== null
                ? formatDurationDHMS(weeklyResetRemaining)
                : "--:--:--"}
            </div>
          </div>

          <div className="flex items-center justify-between rounded-lg bg-[#111827] border border-[#1E293B] px-3 py-2.5">
            <div className="flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 text-[#AF8EC1]" />
              <div>
                <div className="text-xs font-semibold text-slate-200">
                  Parametric Transformer
                </div>
                <div className="text-[10px] text-slate-400">
                  7-day gadget cooldown
                </div>
              </div>
            </div>
            <div className="tabular-nums">
              {transformerRemaining === null ? (
                <span className="text-sm font-bold text-slate-500">--</span>
              ) : transformerReady ? (
                <span className="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2.5 py-0.5 text-xs font-bold text-emerald-300">
                  Ready
                </span>
              ) : (
                <span className="text-sm font-bold text-[#AF8EC1]">
                  {formatDurationDHMS(transformerRemaining)}
                </span>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Respawn Timers (SQLite Persisted) */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Timer className="w-4 h-4 text-[#D4AF37]" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Respawn Timers
            </h3>
          </div>
          <span className="text-[10px] text-slate-400 tabular-nums">
            {timers.length} saved
          </span>
        </div>

        {/* 1-click quick-start buttons */}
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
            className="flex items-center justify-center gap-1.5 rounded-lg bg-[#A5C83B]/15 hover:bg-[#A5C83B]/25 border border-[#A5C83B]/40 px-2.5 py-2 text-xs font-semibold text-[#A5C83B] disabled:opacity-50 transition-colors"
          >
            <Flower2 className="w-3.5 h-3.5" />
            <span>48h Local Specialty</span>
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
            className="flex items-center justify-center gap-1.5 rounded-lg bg-[#EF7938]/15 hover:bg-[#EF7938]/25 border border-[#EF7938]/40 px-2.5 py-2 text-xs font-semibold text-[#EF7938] disabled:opacity-50 transition-colors"
          >
            <Skull className="w-3.5 h-3.5" />
            <span>3m World Boss</span>
          </button>
        </div>

        {/* Preset Picker */}
        {presets.length > 0 && (
          <div className="flex items-center gap-2">
            <select
              value={selectedPresetId || presets[0]?.id || ""}
              onChange={(e) => setSelectedPresetId(e.target.value)}
              className="flex-1 min-w-0 rounded-lg bg-[#111827] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-[#D4AF37]"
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
              className="shrink-0 inline-flex items-center gap-1 rounded-lg bg-[#D4AF37]/20 hover:bg-[#D4AF37]/30 border border-[#D4AF37]/40 px-3 py-1.5 text-xs font-semibold text-[#F0C75E] disabled:opacity-50 transition-colors"
            >
              <Plus className="w-3.5 h-3.5" />
              Start
            </button>
          </div>
        )}

        {/* Custom timer form */}
        <form
          onSubmit={handleCustomSubmit}
          className="rounded-lg bg-[#111827] border border-[#1E293B] p-2.5 space-y-2"
        >
          <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            Custom Respawn Timer
          </div>
          <div className="flex flex-col gap-2">
            <input
              type="text"
              placeholder="Label (e.g., Crystal Chunk Route)"
              value={customLabel}
              onChange={(e) => setCustomLabel(e.target.value)}
              maxLength={120}
              className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-[#D4AF37]"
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
                  className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2 py-1 text-xs text-slate-200 tabular-nums focus:outline-none focus:border-[#D4AF37]"
                />
                <span className="text-[11px] text-slate-400">m</span>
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
                  className="w-full rounded-lg bg-[#161F30] border border-[#1E293B] px-2 py-1 text-xs text-slate-200 tabular-nums focus:outline-none focus:border-[#D4AF37]"
                />
                <span className="text-[11px] text-slate-400">s</span>
              </div>
              <button
                type="submit"
                disabled={busy}
                className="shrink-0 rounded-lg bg-[#D4AF37] hover:bg-[#F0C75E] disabled:opacity-50 px-3 py-1 text-xs font-bold text-[#0B101B] transition-colors"
              >
                Add
              </button>
            </div>
          </div>
        </form>

        {error && <p className="text-[11px] text-rose-300">{error}</p>}

        {/* Live list of persisted timers */}
        {timers.length === 0 ? (
          <div className="rounded-lg bg-[#111827] border border-dashed border-[#1E293B] py-4 text-center text-xs text-slate-500">
            No active respawn timers. Use a quick-start button above.
          </div>
        ) : (
          <div className="space-y-2">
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
                  className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 ${
                    expired
                      ? "bg-emerald-500/10 border-emerald-500/35"
                      : "bg-[#111827] border-[#1E293B]"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <Clock className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                      <span className="truncate text-xs font-semibold text-slate-100">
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
                        <span className="rounded border border-[#D4AF37]/40 bg-[#D4AF37]/15 px-1.5 py-0.5 text-[10px] font-semibold text-[#F0C75E] tabular-nums">
                          {formatGroupedNodeCount(timer.harvested_count)}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 tabular-nums">
                    {expired ? (
                      <span className="rounded-full bg-emerald-500/20 border border-emerald-500/40 px-2.5 py-0.5 text-xs font-bold text-emerald-300">
                        Ready!
                      </span>
                    ) : (
                      <span className="text-xs font-bold text-slate-200">
                        {formatDurationDHMS(remaining)}
                      </span>
                    )}

                    <button
                      type="button"
                      disabled={isDeleting}
                      onClick={() => handleDelete(timer.id)}
                      aria-label={`Delete timer ${timer.label}`}
                      className="rounded p-1 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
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
