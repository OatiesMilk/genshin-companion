import type { NotesResponse, PlannerTodayResponse } from "../types/api";

export const RESIN_REGEN_SECONDS = 480;

export interface InterpolatedResin {
  effectiveResin: number;
  maxResin: number;
  effectiveRecovery: number;
  secondsToNextResin: number;
  isCapped: boolean;
  isOverflow: boolean;
}

export function getElapsedSeconds(fetchedAtIso: string, nowMs: number): number {
  const fetchedMs = Date.parse(fetchedAtIso);
  if (Number.isNaN(fetchedMs)) {
    return 0;
  }
  return Math.max(0, Math.floor((nowMs - fetchedMs) / 1000));
}

export function interpolateResin(
  notes: Pick<
    NotesResponse,
    "current_resin" | "max_resin" | "resin_recovery_seconds" | "fetched_at"
  >,
  nowMs: number
): InterpolatedResin {
  const elapsed = getElapsedSeconds(notes.fetched_at, nowMs);
  let effectiveRecovery = Math.max(0, notes.resin_recovery_seconds - elapsed);

  if (notes.current_resin >= notes.max_resin || effectiveRecovery === 0) {
    const effectiveResin =
      notes.current_resin >= notes.max_resin
        ? notes.current_resin
        : notes.max_resin;
    effectiveRecovery = 0;
    return {
      effectiveResin,
      maxResin: notes.max_resin,
      effectiveRecovery: 0,
      secondsToNextResin: 0,
      isCapped: effectiveResin >= notes.max_resin,
      isOverflow: effectiveResin > notes.max_resin,
    };
  }

  const missingResin = Math.ceil(effectiveRecovery / RESIN_REGEN_SECONDS);
  const effectiveResin = Math.max(
    notes.current_resin,
    Math.min(notes.max_resin, notes.max_resin - missingResin)
  );
  const rem = effectiveRecovery % RESIN_REGEN_SECONDS;
  const secondsToNextResin = rem === 0 ? RESIN_REGEN_SECONDS : rem;

  return {
    effectiveResin,
    maxResin: notes.max_resin,
    effectiveRecovery,
    secondsToNextResin,
    isCapped: effectiveResin >= notes.max_resin,
    isOverflow: false,
  };
}

export function interpolateRemainingSeconds(
  initialRemainingSeconds: number,
  fetchedAtIso: string,
  nowMs: number
): number {
  const elapsed = getElapsedSeconds(fetchedAtIso, nowMs);
  return Math.max(0, initialRemainingSeconds - elapsed);
}

export function getRemainingSecondsToIso(
  targetIso: string,
  nowMs: number
): number {
  const targetMs = Date.parse(targetIso);
  if (Number.isNaN(targetMs)) {
    return 0;
  }
  return Math.max(0, Math.ceil((targetMs - nowMs) / 1000));
}

export function formatMS(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function formatHMS(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const seconds = safe % 60;
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function formatDurationDHMS(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const days = Math.floor(safe / 86400);
  const rem = safe % 86400;
  if (days > 0) {
    return `${days}d ${formatHMS(rem)}`;
  }
  return formatHMS(rem);
}

export function getPlannerRolloverKey(
  today: Pick<PlannerTodayResponse, "next_daily_reset_at" | "next_weekly_reset_at">
): string {
  return `${today.next_daily_reset_at}|${today.next_weekly_reset_at}`;
}

export function shouldTriggerPlannerRollover(
  today: Pick<
    PlannerTodayResponse,
    "next_daily_reset_at" | "next_weekly_reset_at"
  > | null,
  nowMs: number,
  lastTriggeredKey: string | null
): string | null {
  if (!today) return null;
  const key = getPlannerRolloverKey(today);
  if (lastTriggeredKey === key) {
    return null;
  }
  const dailyRem = getRemainingSecondsToIso(today.next_daily_reset_at, nowMs);
  const weeklyRem = getRemainingSecondsToIso(today.next_weekly_reset_at, nowMs);
  if (dailyRem === 0 || weeklyRem === 0) {
    return key;
  }
  return null;
}
