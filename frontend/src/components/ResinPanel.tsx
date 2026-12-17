import { useState } from "react";
import { CheckCircle, Compass, GearSix, Lock, Warning } from "@phosphor-icons/react";
import {
  CommissionIcon,
  ResinIcon,
  TeapotIcon,
  TransformerIcon,
} from "./icons/TeyvatIcons";
import type { NotesResponse } from "../types/api";
import {
  formatDurationDHMS,
  formatHMS,
  formatMS,
  interpolateRemainingSeconds,
  interpolateResin,
} from "../lib/resin";
import {
  formatMinutesToHM,
  getResinSpendingBreakdown,
} from "../lib/resinPlanner";
import { classifyDailyNotesState } from "../lib/welcomeState";

interface ResinPanelProps {
  notes: NotesResponse | null;
  loading: boolean;
  error: string | null;
  nowMs: number;
  hasHoyolabCookies?: boolean | null;
  settingsLoading?: boolean;
  onOpenSettings?: () => void;
}

export function ResinPanel({
  notes,
  loading,
  error,
  nowMs,
  hasHoyolabCookies,
  settingsLoading = false,
  onOpenSettings,
}: ResinPanelProps) {
  const [failedIcons, setFailedIcons] = useState<Record<string, boolean>>({});
  const displayState = classifyDailyNotesState({
    notes,
    loading,
    error,
    hasHoyolabCookies,
    settingsLoading,
  });

  if (displayState === "loading") {
    return (
      <div className="space-y-3">
        <div className="rounded-xl bg-ui-card border border-ui-subtle p-4 animate-pulse space-y-3 shadow-card">
          <div className="h-4 w-32 bg-ui-inset rounded" />
          <div className="h-8 w-28 bg-ui-inset rounded" />
          <div className="h-2 w-full bg-ui-inset rounded-full" />
        </div>
        <div className="rounded-xl bg-ui-card border border-ui-subtle p-4 animate-pulse space-y-2.5 shadow-card">
          <div className="h-4 w-28 bg-ui-inset rounded" />
          <div className="h-8 w-full bg-ui-inset rounded" />
          <div className="h-8 w-full bg-ui-inset rounded" />
        </div>
      </div>
    );
  }

  if (displayState === "unconnected") {
    return (
      <section className="rounded-xl bg-ui-card border border-ui-subtle p-4 shadow-card space-y-3">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text">
            <Lock className="w-4 h-4" weight="duotone" />
          </div>
          <div className="min-w-0 space-y-1">
            <h2 className="text-sm font-bold text-ui-primary">
              Connect HoYoLAB for Real-Time Notes
            </h2>
            <p className="text-xs leading-relaxed text-ui-secondary">
              HoYoLAB sign-in is optional. Connect your session to track live
              Original Resin, Daily Commissions, Serenitea Pot, Parametric
              Transformer, and Expeditions—or keep using the Interactive Map,
              Minimap Tracker, Planner, and Artifact Scorer right away.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => onOpenSettings?.()}
          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-3 py-2 text-xs font-semibold text-ui-gold-ink transition-colors duration-150"
        >
          <Lock className="w-3.5 h-3.5" />
          <span>Connect HoYoLAB</span>
        </button>
      </section>
    );
  }

  if (displayState === "error" || !notes) {
    return (
      <div className="ui-badge-err rounded-xl border p-4 text-xs space-y-3">
        <div className="flex items-start gap-2">
          <Warning className="w-4 h-4 shrink-0 mt-0.5" weight="fill" />
          <span>{error ?? "Unable to load Real-Time Notes."}</span>
        </div>
        {onOpenSettings && (
          <button
            type="button"
            onClick={onOpenSettings}
            className="inline-flex items-center gap-1.5 rounded-lg bg-ui-surface hover:bg-ui-hover border border-ui-subtle px-3 py-1.5 text-xs font-semibold text-ui-primary transition-colors duration-150"
          >
            <GearSix className="w-3.5 h-3.5" weight="duotone" />
            <span>Open Settings</span>
          </button>
        )}
      </div>
    );
  }

  const resin = interpolateResin(notes, nowMs);
  const breakdown = getResinSpendingBreakdown(
    resin.effectiveResin,
    resin.maxResin,
    resin.secondsToNextResin
  );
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

  const finishedCount = notes.expeditions.filter((exp) => {
    const rem =
      exp.status === "Finished"
        ? 0
        : interpolateRemainingSeconds(
            exp.remaining_seconds,
            notes.fetched_at,
            nowMs
          );
    return rem === 0;
  }).length;

  return (
    <div className="space-y-3">
      {error && (
        <div className="ui-badge-warn rounded-xl border px-3 py-2 text-[11px]">
          {error}
        </div>
      )}

      {/* Original Resin Card */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle p-4 shadow-card">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-ui-inset border border-ui-subtle text-ui-gold-text">
              <ResinIcon className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-ui-secondary">
                Original Resin
              </h2>
              <div className="mt-0.5 flex items-baseline gap-1.5 tabular-nums">
                <span className="text-[26px] leading-none font-bold text-ui-primary">
                  {resin.effectiveResin}
                </span>
                <span className="text-sm font-medium text-ui-muted">
                  / {resin.maxResin}
                </span>
                {resin.isOverflow && (
                  <span className="ui-badge-warn ml-1 rounded border px-1.5 py-0.5 text-[10px] font-semibold">
                    +{resin.effectiveResin - resin.maxResin}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="text-right tabular-nums">
            {resin.isCapped ? (
              <span className="ui-badge-warn inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold">
                {resin.isOverflow ? "Overflow" : "Capped"}
              </span>
            ) : (
              <div className="space-y-0.5">
                <div className="text-xs font-semibold text-ui-primary">
                  +1 in {formatMS(resin.secondsToNextResin)}
                </div>
                <div className="text-[11px] text-ui-muted">
                  Full in {formatHMS(resin.effectiveRecovery)}
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="mt-3.5 h-1.5 w-full overflow-hidden rounded-full bg-ui-inset">
          <div
            className={`h-full rounded-full transition-all duration-500 ${
              resin.isCapped ? "bg-amber-500" : "bg-ui-gold"
            }`}
            style={{ width: `${resinPct}%` }}
          />
        </div>

        <div
          className="mt-3 pt-2.5 border-t border-ui-subtle flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] tabular-nums"
          title={`${breakdown.condensed} Condensed Resin · ${breakdown.domains} Domains · ${breakdown.worldBosses} World Bosses · ${breakdown.weeklyBosses} Weekly Bosses`}
        >
          <span className="text-ui-secondary">
            {breakdown.condensed} Condensed · {breakdown.domains} Domains ·{" "}
            {breakdown.worldBosses} Bosses
          </span>
          {!breakdown.isCapped &&
            breakdown.secondsToNext40 !== null &&
            breakdown.next40Target !== null && (
              <span className="font-medium text-ui-gold-text">
                Next {breakdown.next40Target} in{" "}
                {formatMinutesToHM(breakdown.secondsToNext40)}
              </span>
            )}
        </div>
      </section>

      {/* Daily Metrics Strip (Unified 3-Column Card) */}
      <section className="grid grid-cols-3 divide-x divide-ui-subtle rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
        {/* Commissions */}
        <div className="p-3">
          <div className="flex items-center justify-between text-ui-secondary mb-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider">
              Commissions
            </span>
            <CommissionIcon className="w-3.5 h-3.5 text-ui-muted" />
          </div>
          <div className="text-base font-bold text-ui-primary tabular-nums">
            {notes.completed_commissions} / {notes.max_commissions}
          </div>
          <div className="mt-1">
            {notes.claimed_commission_reward ? (
              <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-emerald-500 dark:text-emerald-400">
                <CheckCircle className="w-3.5 h-3.5" weight="fill" />
                Claimed
              </span>
            ) : notes.completed_commissions >= notes.max_commissions ? (
              <span className="text-[10px] font-semibold text-ui-gold-text">
                Ready to Claim
              </span>
            ) : (
              <span className="text-[10px] text-ui-muted">In Progress</span>
            )}
          </div>
        </div>

        {/* Realm Currency */}
        <div className="p-3">
          <div className="flex items-center justify-between text-ui-secondary mb-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider">
              Teapot
            </span>
            <TeapotIcon className="w-3.5 h-3.5 text-ui-muted" />
          </div>
          <div className="text-base font-bold text-ui-primary tabular-nums">
            {notes.realm_currency}
            <span className="text-[11px] font-normal text-ui-muted">
              /{notes.max_realm_currency}
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-ui-inset">
            <div
              className="h-full rounded-full bg-ui-gold transition-all duration-300"
              style={{ width: `${realmPct}%` }}
            />
          </div>
        </div>

        {/* Parametric Transformer */}
        <div className="p-3">
          <div className="flex items-center justify-between text-ui-secondary mb-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider">
              Transformer
            </span>
            <TransformerIcon className="w-3.5 h-3.5 text-ui-muted" />
          </div>
          {transformerReady ? (
            <>
              <div className="text-base font-bold text-emerald-500 dark:text-emerald-400">
                Ready
              </div>
              <div className="mt-1 text-[10px] text-ui-muted">
                Available now
              </div>
            </>
          ) : (
            <>
              <div className="text-sm font-bold text-ui-primary tabular-nums">
                {formatDurationDHMS(transformerRemaining)}
              </div>
              <div className="mt-1 text-[10px] text-ui-muted">Recharging</div>
            </>
          )}
        </div>
      </section>

      {/* Expeditions List (Hairline-Divided Single Card) */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
        <div className="flex items-center justify-between px-3.5 py-2.5 border-b border-ui-subtle">
          <div className="flex items-center gap-2">
            <Compass className="w-4 h-4 text-ui-muted" weight="duotone" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ui-primary">
              Expeditions
            </h3>
          </div>
          <span className="text-[11px] font-medium text-ui-secondary tabular-nums">
            {finishedCount} / {notes.expeditions.length} Finished
          </span>
        </div>

        {notes.expeditions.length === 0 ? (
          <p className="px-3.5 py-4 text-xs text-ui-muted">
            No active expeditions reported.
          </p>
        ) : (
          <div className="divide-y divide-ui-subtle">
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
                  className="flex items-center justify-between gap-3 px-3.5 py-2 hover:bg-ui-hover/60 transition-colors duration-150"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    {showImage ? (
                      <img
                        src={exp.icon ?? undefined}
                        alt={exp.character_name}
                        referrerPolicy="no-referrer"
                        className="h-7 w-7 rounded-full object-cover border border-ui-strong bg-ui-inset shrink-0"
                        onError={() =>
                          setFailedIcons((prev) => ({
                            ...prev,
                            [iconKey]: true,
                          }))
                        }
                      />
                    ) : (
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-ui-gold-border bg-ui-gold-soft text-[11px] font-bold text-ui-gold-text">
                        {initial}
                      </div>
                    )}
                    <span className="truncate text-xs font-medium text-ui-primary">
                      {exp.character_name}
                    </span>
                  </div>

                  <div className="shrink-0 tabular-nums">
                    {isFinished ? (
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-[10px] font-medium text-ui-secondary">
                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                        Finished
                      </span>
                    ) : (
                      <span className="text-xs font-semibold text-ui-secondary">
                        {formatHMS(remaining)}
                      </span>
                    )}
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
