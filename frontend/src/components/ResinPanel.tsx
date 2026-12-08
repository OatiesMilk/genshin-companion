import { useState } from "react";
import {
  CheckCircle2,
  Coins,
  Compass,
  Droplets,
  ScrollText,
  Sparkles,
} from "lucide-react";
import type { NotesResponse } from "../types/api";
import {
  formatDurationDHMS,
  formatHMS,
  formatMS,
  interpolateRemainingSeconds,
  interpolateResin,
} from "../lib/resin";

interface ResinPanelProps {
  notes: NotesResponse | null;
  loading: boolean;
  error: string | null;
  nowMs: number;
}

export function ResinPanel({
  notes,
  loading,
  error,
  nowMs,
}: ResinPanelProps) {
  const [failedIcons, setFailedIcons] = useState<Record<string, boolean>>({});

  if (loading && !notes) {
    return (
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-4 animate-pulse space-y-3">
        <div className="h-4 w-32 bg-[#1E293B] rounded" />
        <div className="h-8 w-24 bg-[#1E293B] rounded" />
        <div className="h-2.5 w-full bg-[#1E293B] rounded" />
      </div>
    );
  }

  if (!notes) {
    return (
      <div className="rounded-xl bg-[#161F30] border border-rose-500/30 p-4 text-xs text-rose-200">
        {error ?? "Unable to load Real-Time Notes."}
      </div>
    );
  }

  const resin = interpolateResin(notes, nowMs);
  const resinPct = Math.min(
    100,
    Math.round((resin.effectiveResin / Math.max(1, resin.maxResin)) * 100)
  );
  const transformerRemaining = notes.parametric_transformer_ready
    ? 0
    : interpolateRemainingSeconds(
        notes.parametric_transformer_recovery_seconds,
        notes.fetched_at,
        nowMs
      );
  const transformerReady =
    notes.parametric_transformer_ready || transformerRemaining === 0;

  const realmPct = Math.min(
    100,
    Math.round(
      (notes.realm_currency / Math.max(1, notes.max_realm_currency)) * 100
    )
  );

  return (
    <div className="space-y-3">
      {error && (
        <div className="rounded-lg bg-amber-500/10 border border-amber-500/30 px-3 py-2 text-[11px] text-amber-200">
          {error}
        </div>
      )}

      {/* Original Resin Card */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-4 shadow-lg">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#4CC2F1]/10 border border-[#4CC2F1]/30 text-[#4CC2F1]">
              <Droplets className="w-5 h-5" />
            </div>
            <div>
              <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Original Resin
              </div>
              <div className="flex items-baseline gap-1.5 tabular-nums">
                <span className="text-2xl font-bold text-slate-100">
                  {resin.effectiveResin}
                </span>
                <span className="text-sm font-medium text-slate-400">
                  / {resin.maxResin}
                </span>
                {resin.isOverflow && (
                  <span className="ml-1.5 rounded px-1.5 py-0.5 text-[10px] font-semibold bg-amber-500/15 text-amber-300 border border-amber-500/30">
                    Overflow +{resin.effectiveResin - resin.maxResin}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="text-right tabular-nums">
            {resin.isCapped ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 border border-amber-500/30 px-2.5 py-1 text-[11px] font-semibold text-amber-300">
                {resin.isOverflow ? "Overflow" : "Capped"}
              </span>
            ) : (
              <div className="space-y-0.5">
                <div className="text-xs font-semibold text-[#F0C75E]">
                  +1 in {formatMS(resin.secondsToNextResin)}
                </div>
                <div className="text-[11px] text-slate-400">
                  Full in {formatHMS(resin.effectiveRecovery)}
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[#0B101B] border border-[#1E293B]">
          <div
            className={`h-full rounded-full transition-all duration-500 ${
              resin.isCapped
                ? "bg-gradient-to-r from-amber-500 to-[#F0C75E]"
                : "bg-gradient-to-r from-[#4CC2F1] to-[#F0C75E]"
            }`}
            style={{ width: `${resinPct}%` }}
          />
        </div>
      </div>

      {/* Daily Status Row */}
      <div className="grid grid-cols-3 gap-2">
        {/* Commissions */}
        <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider">
              Commissions
            </span>
            <ScrollText className="w-3.5 h-3.5 text-[#F0C75E]" />
          </div>
          <div className="text-base font-bold text-slate-100 tabular-nums">
            {notes.completed_commissions} / {notes.max_commissions}
          </div>
          <div className="mt-1">
            {notes.claimed_commission_reward ? (
              <span className="inline-flex items-center gap-1 text-[10px] font-medium text-emerald-400">
                <CheckCircle2 className="w-3 h-3" />
                Claimed
              </span>
            ) : notes.completed_commissions >= notes.max_commissions ? (
              <span className="text-[10px] font-medium text-[#F0C75E]">
                Ready to Claim
              </span>
            ) : (
              <span className="text-[10px] text-slate-400">In Progress</span>
            )}
          </div>
        </div>

        {/* Realm Currency */}
        <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider">
              Teapot
            </span>
            <Coins className="w-3.5 h-3.5 text-[#D4AF37]" />
          </div>
          <div className="text-base font-bold text-slate-100 tabular-nums">
            {notes.realm_currency}
            <span className="text-[11px] font-normal text-slate-400">
              /{notes.max_realm_currency}
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#0B101B]">
            <div
              className="h-full rounded-full bg-[#D4AF37]"
              style={{ width: `${realmPct}%` }}
            />
          </div>
        </div>

        {/* Parametric Transformer */}
        <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3">
          <div className="flex items-center justify-between text-slate-400 mb-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider">
              Transformer
            </span>
            <Sparkles className="w-3.5 h-3.5 text-[#AF8EC1]" />
          </div>
          {transformerReady ? (
            <>
              <div className="text-base font-bold text-emerald-400">Ready</div>
              <div className="mt-1 text-[10px] text-slate-400">
                Available now
              </div>
            </>
          ) : (
            <>
              <div className="text-sm font-bold text-slate-100 tabular-nums">
                {formatDurationDHMS(transformerRemaining)}
              </div>
              <div className="mt-1 text-[10px] text-slate-400">Recharging</div>
            </>
          )}
        </div>
      </div>

      {/* Expeditions List */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5">
        <div className="flex items-center justify-between mb-2.5">
          <div className="flex items-center gap-2">
            <Compass className="w-4 h-4 text-[#D4AF37]" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Expeditions
            </h3>
          </div>
          <span className="text-[11px] text-slate-400 tabular-nums">
            {
              notes.expeditions.filter((exp) => {
                const rem =
                  exp.status === "Finished"
                    ? 0
                    : interpolateRemainingSeconds(
                        exp.remaining_seconds,
                        notes.fetched_at,
                        nowMs
                      );
                return rem === 0;
              }).length
            }{" "}
            / {notes.expeditions.length} Finished
          </span>
        </div>

        {notes.expeditions.length === 0 ? (
          <p className="text-xs text-slate-500 py-2">
            No active expeditions reported.
          </p>
        ) : (
          <div className="space-y-2">
            {notes.expeditions.map((exp, idx) => {
              const remaining =
                exp.status === "Finished"
                  ? 0
                  : interpolateRemainingSeconds(
                      exp.remaining_seconds,
                      notes.fetched_at,
                      nowMs
                    );
              const isFinished = remaining === 0 || exp.status === "Finished";
              const iconKey = `${idx}:${exp.icon ?? ""}`;
              const showImage = Boolean(exp.icon) && !failedIcons[iconKey];
              const initial =
                exp.character_name.trim().charAt(0).toUpperCase() || "?";

              return (
                <div
                  key={`${exp.character_name}-${idx}`}
                  className="flex items-center justify-between gap-3 rounded-lg bg-[#111827] border border-[#1E293B] px-3 py-2"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    {showImage ? (
                      <img
                        src={exp.icon ?? undefined}
                        alt={exp.character_name}
                        className="h-7 w-7 rounded-full object-cover border border-[#2D3B55] bg-[#0B101B]"
                        onError={() =>
                          setFailedIcons((prev) => ({
                            ...prev,
                            [iconKey]: true,
                          }))
                        }
                      />
                    ) : (
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#1C263B] border border-[#D4AF37]/40 text-xs font-bold text-[#F0C75E]">
                        {initial}
                      </div>
                    )}
                    <span className="truncate text-xs font-medium text-slate-200">
                      {exp.character_name}
                    </span>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 tabular-nums">
                    {isFinished ? (
                      <span className="rounded-full bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                        Finished
                      </span>
                    ) : (
                      <>
                        <span className="text-xs font-medium text-slate-300">
                          {formatHMS(remaining)}
                        </span>
                        <span className="rounded-full bg-sky-500/15 border border-sky-500/30 px-2 py-0.5 text-[10px] font-semibold text-sky-300">
                          Ongoing
                        </span>
                      </>
                    )}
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
