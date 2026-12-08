import { describe, expect, it } from "vitest";
import {
  formatDurationDHMS,
  formatHMS,
  formatMS,
  getRemainingSecondsToIso,
  interpolateRemainingSeconds,
  interpolateResin,
  shouldTriggerPlannerRollover,
} from "../lib/resin";

describe("interpolateResin", () => {
  const fetchedAt = "2026-12-08T10:00:00Z";
  const baseMs = Date.parse(fetchedAt);

  it("matches exact recovery boundary at t=0 and ticks down 1s at a time", () => {
    const snapshot = {
      current_resin: 142,
      max_resin: 200,
      resin_recovery_seconds: 58 * 480, // 27840
      fetched_at: fetchedAt,
    };

    const atZero = interpolateResin(snapshot, baseMs);
    expect(atZero.effectiveResin).toBe(142);
    expect(atZero.secondsToNextResin).toBe(480);
    expect(atZero.effectiveRecovery).toBe(27840);
    expect(atZero.isCapped).toBe(false);

    const atOneSec = interpolateResin(snapshot, baseMs + 1000);
    expect(atOneSec.effectiveResin).toBe(142);
    expect(atOneSec.secondsToNextResin).toBe(479);
    expect(atOneSec.effectiveRecovery).toBe(27839);

    const atOneResin = interpolateResin(snapshot, baseMs + 480 * 1000);
    expect(atOneResin.effectiveResin).toBe(143);
    expect(atOneResin.secondsToNextResin).toBe(480);
    expect(atOneResin.effectiveRecovery).toBe(57 * 480);
  });

  it("caps cleanly at max_resin when recovery hits zero", () => {
    const snapshot = {
      current_resin: 199,
      max_resin: 200,
      resin_recovery_seconds: 480,
      fetched_at: fetchedAt,
    };

    const capped = interpolateResin(snapshot, baseMs + 600 * 1000);
    expect(capped.effectiveResin).toBe(200);
    expect(capped.effectiveRecovery).toBe(0);
    expect(capped.secondsToNextResin).toBe(0);
    expect(capped.isCapped).toBe(true);
    expect(capped.isOverflow).toBe(false);
  });

  it("preserves overflow resin above max_resin", () => {
    const snapshot = {
      current_resin: 215,
      max_resin: 200,
      resin_recovery_seconds: 0,
      fetched_at: fetchedAt,
    };

    const overflow = interpolateResin(snapshot, baseMs + 120 * 1000);
    expect(overflow.effectiveResin).toBe(215);
    expect(overflow.effectiveRecovery).toBe(0);
    expect(overflow.secondsToNextResin).toBe(0);
    expect(overflow.isCapped).toBe(true);
    expect(overflow.isOverflow).toBe(true);
  });

  it("handles effectiveRecovery === 0 when current_resin < max_resin", () => {
    const snapshot = {
      current_resin: 150,
      max_resin: 200,
      resin_recovery_seconds: 0,
      fetched_at: fetchedAt,
    };
    const res = interpolateResin(snapshot, baseMs);
    expect(res.effectiveResin).toBe(200);
    expect(res.effectiveRecovery).toBe(0);
    expect(res.secondsToNextResin).toBe(0);
    expect(res.isCapped).toBe(true);
    expect(res.isOverflow).toBe(false);
  });

  it("clamps clock skew when fetched_at is in the future", () => {
    const snapshot = {
      current_resin: 100,
      max_resin: 200,
      resin_recovery_seconds: 100 * 480,
      fetched_at: fetchedAt,
    };
    const res = interpolateResin(snapshot, baseMs - 30_000);
    expect(res.effectiveResin).toBe(100);
    expect(res.effectiveRecovery).toBe(48000);
    expect(res.secondsToNextResin).toBe(480);
  });

  it("handles 480s modulo boundaries accurately", () => {
    const snapshot = {
      current_resin: 198,
      max_resin: 200,
      resin_recovery_seconds: 960,
      fetched_at: fetchedAt,
    };
    const at479 = interpolateResin(snapshot, baseMs + 479 * 1000);
    expect(at479.effectiveResin).toBe(198);
    expect(at479.secondsToNextResin).toBe(1);

    const at480 = interpolateResin(snapshot, baseMs + 480 * 1000);
    expect(at480.effectiveResin).toBe(199);
    expect(at480.secondsToNextResin).toBe(480);

    const at481 = interpolateResin(snapshot, baseMs + 481 * 1000);
    expect(at481.effectiveResin).toBe(199);
    expect(at481.secondsToNextResin).toBe(479);
  });
});

describe("countdown helpers and formatting", () => {
  it("clamps remaining seconds to zero", () => {
    const fetchedAt = "2026-12-08T10:00:00Z";
    const baseMs = Date.parse(fetchedAt);

    expect(interpolateRemainingSeconds(120, fetchedAt, baseMs + 30_000)).toBe(
      90
    );
    expect(interpolateRemainingSeconds(120, fetchedAt, baseMs + 200_000)).toBe(
      0
    );
  });

  it("computes remaining seconds to ISO target", () => {
    const target = "2026-12-08T20:00:00Z";
    const targetMs = Date.parse(target);

    expect(getRemainingSecondsToIso(target, targetMs - 10_000)).toBe(10);
    expect(getRemainingSecondsToIso(target, targetMs)).toBe(0);
    expect(getRemainingSecondsToIso(target, targetMs + 5000)).toBe(0);
  });

  it("formats MM:SS, HH:MM:SS, and Dd HH:MM:SS cleanly", () => {
    expect(formatMS(65)).toBe("01:05");
    expect(formatHMS(3661)).toBe("01:01:01");
    expect(formatDurationDHMS(172800 + 3661)).toBe("2d 01:01:01");
  });

  it("triggers planner rollover at most once per reset target pair", () => {
    const today = {
      next_daily_reset_at: "2026-12-08T20:00:00Z",
      next_weekly_reset_at: "2026-12-13T20:00:00Z",
    };
    const dailyMs = Date.parse(today.next_daily_reset_at);

    expect(shouldTriggerPlannerRollover(today, dailyMs - 1000, null)).toBeNull();

    const firstKey = shouldTriggerPlannerRollover(today, dailyMs, null);
    expect(firstKey).toBe("2026-12-08T20:00:00Z|2026-12-13T20:00:00Z");

    // Guard prevents duplicate trigger on subsequent ticks
    expect(
      shouldTriggerPlannerRollover(today, dailyMs + 1000, firstKey)
    ).toBeNull();

    // New target after refetch enables next day's rollover
    const nextDay = {
      next_daily_reset_at: "2026-12-09T20:00:00Z",
      next_weekly_reset_at: "2026-12-13T20:00:00Z",
    };
    expect(
      shouldTriggerPlannerRollover(nextDay, Date.parse(nextDay.next_daily_reset_at), firstKey)
    ).toBe("2026-12-09T20:00:00Z|2026-12-13T20:00:00Z");
  });
});
