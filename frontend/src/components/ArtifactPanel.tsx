import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Download,
  GitCompare,
  History,
  Keyboard,
  Pin,
  PinOff,
  ScanLine,
  Sparkles,
  Trash2,
  Trophy,
  X,
} from "lucide-react";
import {
  compareArtifacts,
  getPlannerBuildCharacterNames,
  isCharacterInActiveBuilds,
} from "../lib/artifactCompare";
import { ElementIcon } from "./icons/TeyvatIcons";
import type { ArtifactError } from "../hooks/useArtifacts";
import type {
  ArtifactSourceMode,
  CharacterBuildResponse,
  RollTier,
  ScannedArtifact,
} from "../types/api";

interface ArtifactPanelProps {
  artifacts: ScannedArtifact[];
  selectedArtifact: ScannedArtifact | null;
  activeBuilds?: CharacterBuildResponse[];
  loading: boolean;
  scanning: boolean;
  exporting: boolean;
  error: ArtifactError | null;
  hotkeyLabel: string;
  onSelectArtifact: (artifactId: number) => void;
  onScanNow: () => Promise<ScannedArtifact | null>;
  onDeleteArtifact: (artifactId: number) => Promise<boolean>;
  onClearHistory: () => Promise<boolean>;
  onExportGood: () => Promise<void>;
}

const ROLL_TIER_STYLES: Record<RollTier, { label: string; className: string }> = {
  max: {
    label: "max",
    className: "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text",
  },
  high: {
    label: "high",
    className: "bg-ui-inset border-ui-strong text-ui-primary",
  },
  mid: {
    label: "mid",
    className: "bg-ui-inset border-ui-subtle text-ui-secondary",
  },
  low: {
    label: "low",
    className: "bg-ui-inset border-ui-subtle text-ui-muted",
  },
};

const SOURCE_MODE_STYLES: Record<ArtifactSourceMode, string> = {
  ocr: "bg-ui-inset border-ui-subtle text-ui-secondary",
  fixture: "bg-ui-inset border-ui-subtle text-ui-secondary",
  mock: "bg-ui-inset border-ui-subtle text-ui-secondary",
};

const ELEMENT_BADGE_STYLES: Record<string, string> = {
  Pyro: "bg-ui-inset border-ui-subtle text-ui-secondary",
  Hydro: "bg-ui-inset border-ui-subtle text-ui-secondary",
  Electro: "bg-ui-inset border-ui-subtle text-ui-secondary",
  Cryo: "bg-ui-inset border-ui-subtle text-ui-secondary",
  Dendro: "bg-ui-inset border-ui-subtle text-ui-secondary",
  Anemo: "bg-ui-inset border-ui-subtle text-ui-secondary",
  Geo: "bg-ui-inset border-ui-subtle text-ui-secondary",
};

function formatStatValue(value: number, isPercent: boolean): string {
  if (isPercent) {
    return `${value.toFixed(1)}%`;
  }
  return Number.isInteger(value)
    ? value.toLocaleString("en-US")
    : value.toFixed(1);
}

function formatScannedTime(iso: string): string {
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return "";
  return new Date(parsed).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function ArtifactPanel({
  artifacts,
  selectedArtifact,
  activeBuilds = [],
  loading,
  scanning,
  exporting,
  error,
  hotkeyLabel,
  onSelectArtifact,
  onScanNow,
  onDeleteArtifact,
  onClearHistory,
  onExportGood,
}: ArtifactPanelProps) {
  const [deletingIds, setDeletingIds] = useState<Record<number, boolean>>({});
  const [clearing, setClearing] = useState(false);
  const [pinnedBaselineId, setPinnedBaselineId] = useState<number | null>(null);

  const activeBuildNames = useMemo(
    () => getPlannerBuildCharacterNames(activeBuilds),
    [activeBuilds]
  );

  const pinnedBaseline = useMemo(
    () =>
      pinnedBaselineId !== null
        ? artifacts.find((a) => a.id === pinnedBaselineId) ?? null
        : null,
    [artifacts, pinnedBaselineId]
  );

  const comparison = useMemo(() => {
    if (!pinnedBaseline || !selectedArtifact) return null;
    if (pinnedBaseline.id === selectedArtifact.id) return null;
    return compareArtifacts(pinnedBaseline, selectedArtifact);
  }, [pinnedBaseline, selectedArtifact]);

  const formatSigned = (val: number, suffix = "") => {
    const sign = val > 0 ? "+" : "";
    return `${sign}${val.toFixed(1)}${suffix}`;
  };

  const deltaTone = (val: number) =>
    val > 0
      ? "text-emerald-600 dark:text-emerald-400"
      : val < 0
        ? "text-rose-600 dark:text-rose-400"
        : "text-ui-muted";

  const handleDelete = async (artifactId: number) => {
    setDeletingIds((prev) => ({ ...prev, [artifactId]: true }));
    try {
      if (await onDeleteArtifact(artifactId)) {
        setPinnedBaselineId((pinned) => pinned === artifactId ? null : pinned);
      }
    } finally {
      setDeletingIds((prev) => ({ ...prev, [artifactId]: false }));
    }
  };

  const handleClear = async () => {
    if (clearing || artifacts.length === 0) return;
    setClearing(true);
    try {
      if (await onClearHistory()) setPinnedBaselineId(null);
    } finally {
      setClearing(false);
    }
  };

  return (
    <div className="space-y-3">
      {/* Action Header Bar */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle p-3 shadow-card space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="inline-flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wider text-ui-primary">
            <Sparkles className="w-5 h-5 text-ui-gold-text" />
            <span>Artifact Scorer</span>
          </div>
          <span className="inline-flex items-center gap-1 rounded-md bg-ui-inset border border-ui-subtle px-2 py-0.5 text-sm font-mono text-ui-gold-text">
            <Keyboard className="w-4 h-4" />
            <span>{hotkeyLabel}</span>
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={scanning}
            onClick={() => void onScanNow()}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-60 px-3 py-2 text-sm font-bold text-ui-gold-ink transition-colors duration-150"
          >
            <ScanLine
              className={`w-4 h-4 ${scanning ? "animate-pulse" : ""}`}
            />
            <span>{scanning ? "Scanning..." : "Scan Now"}</span>
          </button>

            <button
            type="button"
            disabled={exporting || artifacts.length === 0}
            onClick={() => void onExportGood()}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle disabled:opacity-50 px-3 py-2 text-sm font-semibold text-ui-primary transition-colors duration-150"
          >
            <Download className="w-4 h-4" />
            <span>{exporting ? "Exporting..." : "Export GOOD"}</span>
          </button>
        </div>
      </section>

      {/* Dedicated Artifact Error Banner */}
      {error && (
        <div
          role="alert"
          className="ui-badge-err flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm"
        >
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <div className="leading-relaxed">
            {error.kind === "scan" && (
              <strong className="block">Scan failed. No new result.</strong>
            )}
            {error.message}
            {error.kind === "scan" && error.operation && (
              <span className="block">{error.operation.message}</span>
            )}
          </div>
        </div>
      )}

      {/* Side-by-Side Comparison Panel (when a baseline is pinned) */}
      {pinnedBaseline && selectedArtifact && (
        <section className="rounded-xl bg-ui-card border border-ui-gold-border shadow-card overflow-hidden">
          <div className="flex items-center justify-between gap-2 px-3.5 py-2 border-b border-ui-subtle bg-ui-gold-soft/60">
            <div className="flex items-center gap-1.5 min-w-0">
              <GitCompare className="w-5 h-5 text-ui-gold-text shrink-0" />
              <span className="truncate text-sm font-semibold text-ui-primary">
                {comparison
                  ? `vs. ${pinnedBaseline.set} (+${pinnedBaseline.level})`
                  : `Pinned Baseline: ${pinnedBaseline.set} (+${pinnedBaseline.level})`}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setPinnedBaselineId(null)}
              className="inline-flex items-center gap-1 rounded-md bg-ui-card hover:bg-ui-hover border border-ui-subtle px-2 py-0.5 text-xs font-semibold text-ui-secondary hover:text-ui-primary transition-colors duration-150 shrink-0"
            >
              <X className="w-4 h-4" />
              <span>Clear Compare</span>
            </button>
          </div>

          {!comparison ? (
            <div className="px-3.5 py-2 text-sm text-ui-secondary">
              Select another scan from history or press{" "}
              <span className="font-mono font-semibold text-ui-primary">
                {hotkeyLabel}
              </span>{" "}
              to compare side-by-side.
            </div>
          ) : (
            <div className="divide-y divide-ui-subtle">
              {!comparison.sameSlot && (
                <div className="px-3.5 py-1.5 text-xs text-amber-600 dark:text-amber-300 bg-amber-500/10">
                  Comparing different slots ({pinnedBaseline.slot_label} vs.{" "}
                  {selectedArtifact.slot_label})
                </div>
              )}

              <div className="grid grid-cols-3 divide-x divide-ui-subtle tabular-nums text-center">
                <div className="px-2 py-2">
                  <div className="text-xs text-ui-muted">CV Delta</div>
                  <div
                    className={`text-sm font-bold ${deltaTone(comparison.cvDelta)}`}
                  >
                    {formatSigned(comparison.cvDelta)}
                  </div>
                </div>
                <div className="px-2 py-2">
                  <div className="text-xs text-ui-muted">RV% Delta</div>
                  <div
                    className={`text-sm font-bold ${deltaTone(comparison.rvDelta)}`}
                  >
                    {formatSigned(comparison.rvDelta, "%")}
                  </div>
                </div>
                <div className="px-2 py-2">
                  <div className="text-xs text-ui-muted">Proj. Avg CV</div>
                  <div
                    className={`text-sm font-bold ${deltaTone(comparison.projectedAvgCvDelta)}`}
                  >
                    {formatSigned(comparison.projectedAvgCvDelta)}
                  </div>
                </div>
              </div>

              <div className="divide-y divide-ui-subtle">
                {comparison.substatRows.map((row) => (
                  <div
                    key={row.key}
                    className="flex items-center justify-between gap-2 px-3.5 py-1.5 text-sm tabular-nums"
                  >
                    <span className="truncate text-ui-secondary">
                      {row.label}
                    </span>
                    <div className="flex items-center gap-2 shrink-0">
                      <span className="text-ui-muted">
                        {row.baselineValue !== null
                          ? formatStatValue(row.baselineValue, row.isPercent)
                          : "—"}
                      </span>
                      <span className="text-ui-muted">→</span>
                      <span className="font-semibold text-ui-primary">
                        {row.candidateValue !== null
                          ? formatStatValue(row.candidateValue, row.isPercent)
                          : "—"}
                      </span>
                      {row.delta !== null && (
                        <span
                          className={`w-12 text-right font-bold ${deltaTone(row.delta)}`}
                        >
                          {formatSigned(row.delta, row.isPercent ? "%" : "")}
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* Main Scanned Artifact Card */}
      {loading && artifacts.length === 0 ? (
        <div className="rounded-xl bg-ui-card border border-ui-subtle p-4 animate-pulse space-y-3 shadow-card">
          <div className="h-4 w-44 bg-ui-inset rounded" />
          <div className="h-10 w-full bg-ui-inset rounded" />
          <div className="space-y-2">
            <div className="h-7 w-full bg-ui-inset rounded" />
            <div className="h-7 w-full bg-ui-inset rounded" />
            <div className="h-7 w-full bg-ui-inset rounded" />
          </div>
        </div>
      ) : !selectedArtifact ? (
        <div className="rounded-xl bg-ui-card border border-dashed border-ui-strong p-6 text-center space-y-2 shadow-card">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text">
            <ScanLine className="w-5 h-5" />
          </div>
          <h3 className="text-sm font-semibold text-ui-primary">
            No Scanned Artifacts Yet
          </h3>
          <p className="text-sm leading-relaxed text-ui-secondary">
            Open an artifact card on Monitor 1 and press{" "}
            <span className="font-mono font-semibold text-ui-gold-text">
              {hotkeyLabel}
            </span>{" "}
            or click <span className="font-semibold text-ui-primary">Scan Now</span>.
          </p>
        </div>
      ) : (
        <section className="rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
          {error?.kind === "scan" && (
            <div className="flex items-center gap-1.5 bg-ui-gold-soft px-3.5 py-2 text-sm font-semibold text-ui-gold-text">
              <History className="h-4 w-4" aria-hidden="true" />
              Previous scan
              <time dateTime={selectedArtifact.scanned_at} className="ml-auto tabular-nums">
                {formatScannedTime(selectedArtifact.scanned_at)}
              </time>
            </div>
          )}
          {/* Artifact Identity + CV/RV Callouts */}
          <div className="p-3.5 border-b border-ui-subtle flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 py-0.5 text-xs font-bold text-ui-gold-text tabular-nums">
                  {selectedArtifact.rarity}★
                </span>
                <span className="rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-xs font-bold text-ui-primary tabular-nums">
                  +{selectedArtifact.level}
                </span>
                <span className="text-xs font-medium text-ui-secondary truncate">
                  {selectedArtifact.slot_label}
                </span>
                <span
                  className={`rounded border px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wider ${
                    SOURCE_MODE_STYLES[selectedArtifact.source_mode]
                  }`}
                >
                  {selectedArtifact.source_mode}
                </span>
              </div>
              <h3 className="mt-1.5 text-sm font-bold text-ui-primary leading-snug">
                {selectedArtifact.set}
              </h3>
              <button
                type="button"
                onClick={() =>
                  setPinnedBaselineId((prev) =>
                    prev === selectedArtifact.id ? null : selectedArtifact.id
                  )
                }
                className={`mt-1.5 inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-semibold transition-colors duration-150 ${
                  pinnedBaseline?.id === selectedArtifact.id
                    ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                    : "bg-ui-inset hover:bg-ui-hover border-ui-subtle text-ui-secondary hover:text-ui-primary"
                }`}
              >
                {pinnedBaseline?.id === selectedArtifact.id ? (
                  <>
                    <PinOff className="w-4 h-4" />
                    <span>Pinned Baseline</span>
                  </>
                ) : (
                  <>
                    <Pin className="w-4 h-4" />
                    <span>Pin to Compare</span>
                  </>
                )}
              </button>
            </div>

            <div className="flex flex-col items-end gap-1 shrink-0 tabular-nums">
              <span className="rounded-md bg-ui-gold-soft border border-ui-gold-border px-2 py-0.5 text-sm font-bold text-ui-gold-text">
                CV {selectedArtifact.cv.toFixed(1)}
              </span>
              <span className="ui-badge-info rounded-md border px-2 py-0.5 text-xs font-bold">
                RV {selectedArtifact.rv_percent.toFixed(1)}%
              </span>
            </div>
          </div>

          {/* Main Stat Highlight Strip */}
          <div className="flex items-center justify-between bg-ui-inset/70 border-b border-ui-subtle px-3.5 py-2.5">
            <div>
              <div className="text-sm font-semibold uppercase tracking-wider text-ui-muted">
                Main Stat
              </div>
              <div className="text-sm font-semibold text-ui-primary">
                {selectedArtifact.main_stat}
              </div>
            </div>
            <div className="text-base font-bold text-ui-gold-text tabular-nums">
              {formatStatValue(
                selectedArtifact.main_stat_value,
                selectedArtifact.main_stat_is_percent
              )}
            </div>
          </div>

          {/* Substats Table (Hairline-Divided) */}
          <div className="border-b border-ui-subtle">
            <div className="flex items-center justify-between px-3.5 py-2 text-sm font-semibold uppercase tracking-wider text-ui-muted">
              <span>Substats ({selectedArtifact.substats.length})</span>
              <span>Rolls · Tier · RV%</span>
            </div>

            {selectedArtifact.substats.length === 0 ? (
              <div className="px-3.5 pb-3 text-xs text-ui-muted">
                No substats detected.
              </div>
            ) : (
              <div className="divide-y divide-ui-subtle">
                {selectedArtifact.substats.map((sub) => {
                  const tier = ROLL_TIER_STYLES[sub.roll_tier];
                  return (
                    <div
                      key={sub.key}
                      className="flex items-center justify-between gap-2 px-3.5 py-2"
                    >
                      <div className="min-w-0 flex items-center gap-2">
                        <span className="truncate text-sm font-medium text-ui-secondary">
                          {sub.label}
                        </span>
                        <span className="text-sm font-bold text-ui-primary tabular-nums shrink-0">
                          +{formatStatValue(sub.value, sub.is_percent)}
                        </span>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0 tabular-nums">
                        <span className="rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-xs font-semibold text-ui-secondary">
                          ×{sub.estimated_rolls}
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 text-xs font-bold uppercase ${tier.className}`}
                        >
                          {tier.label}
                        </span>
                        <span className="w-12 text-right text-xs font-semibold text-ui-primary">
                          {sub.rv_percent.toFixed(1)}%
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Projected +20 Potential (Split Strip) */}
          <div className="border-b border-ui-subtle bg-ui-inset/50">
            <div className="flex items-center justify-between px-3.5 pt-2.5 pb-1">
              <span className="text-sm font-semibold uppercase tracking-wider text-ui-muted">
                Projected +20 Potential
              </span>
              {selectedArtifact.level >= 20 && (
                <span className="text-xs font-semibold text-emerald-500 dark:text-emerald-400">
                  Max Level Reached
                </span>
              )}
            </div>
            <div className="grid grid-cols-2 divide-x divide-ui-subtle tabular-nums">
              <div className="px-3.5 py-2">
                <div className="text-xs text-ui-muted">Projected CV</div>
                <div className="text-sm font-bold text-ui-gold-text">
                  {selectedArtifact.projected_min_cv.toFixed(1)} –{" "}
                  {selectedArtifact.projected_max_cv.toFixed(1)}
                </div>
                <div className="text-xs text-ui-secondary">
                  Avg {selectedArtifact.projected_avg_cv.toFixed(1)}
                </div>
              </div>

              <div className="px-3.5 py-2">
                <div className="text-xs text-ui-muted">Projected RV%</div>
                <div className="text-sm font-bold text-ui-primary">
                  {selectedArtifact.projected_min_rv.toFixed(1)}% –{" "}
                  {selectedArtifact.projected_max_rv.toFixed(1)}%
                </div>
                <div className="text-xs text-ui-secondary">
                  Current {selectedArtifact.rv_percent.toFixed(1)}%
                </div>
              </div>
            </div>
          </div>

          {/* Top-3 Character Matches */}
          <div>
            <div className="flex items-center gap-1.5 px-3.5 py-2 text-sm font-semibold uppercase tracking-wider text-ui-muted">
              <Trophy className="w-5 h-5 text-ui-gold-text" />
              <span>Top Character Matches</span>
            </div>

            {selectedArtifact.top_characters.length === 0 ? (
              <div className="px-3.5 pb-3 text-xs text-ui-muted">
                No matching character builds found.
              </div>
            ) : (
              <div className="divide-y divide-ui-subtle">
                {[...selectedArtifact.top_characters]
                  .sort((a, b) => {
                    const aBuilding = isCharacterInActiveBuilds(
                      a.name,
                      activeBuildNames
                    );
                    const bBuilding = isCharacterInActiveBuilds(
                      b.name,
                      activeBuildNames
                    );
                    if (aBuilding !== bBuilding && Math.abs(a.score - b.score) <= 5) {
                      return aBuilding ? -1 : 1;
                    }
                    return b.score - a.score;
                  })
                  .map((match, idx) => {
                    const elementStyle =
                      ELEMENT_BADGE_STYLES[match.element] ??
                      "bg-ui-inset border-ui-subtle text-ui-secondary";
                    const isBuilding = isCharacterInActiveBuilds(
                      match.name,
                      activeBuildNames
                    );
                    return (
                      <div
                        key={`${match.name}-${idx}`}
                        className="px-3.5 py-2 space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className="text-xs font-bold text-ui-muted tabular-nums">
                              #{idx + 1}
                            </span>
                            <span className="truncate text-sm font-semibold text-ui-primary">
                              {match.name}
                            </span>
                            {isBuilding && (
                              <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 py-0.5 text-xs font-bold uppercase tracking-wider text-ui-gold-text shrink-0">
                                Building
                              </span>
                            )}
                            <span
                              className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs font-semibold ${elementStyle}`}
                            >
                              <ElementIcon element={match.element} className="w-4 h-4" />
                              <span>{match.element}</span>
                            </span>
                          </div>
                          <span className="shrink-0 text-sm font-bold text-ui-gold-text tabular-nums">
                            {match.score.toFixed(1)}
                          </span>
                        </div>

                      {match.reasons.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {match.reasons.map((reason, rIdx) => (
                            <span
                              key={`${reason}-${rIdx}`}
                              className="rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-xs text-ui-secondary"
                            >
                              {reason}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>
      )}

      {/* Session History List */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
        <div className="flex items-center justify-between gap-2 px-3.5 py-2.5 border-b border-ui-subtle">
          <div className="flex items-center gap-2">
            <History className="w-5 h-5 text-ui-gold-text" />
            <h3 className="text-sm font-semibold uppercase tracking-wider text-ui-primary">
              Session History
            </h3>
            <span className="rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-xs font-semibold text-ui-secondary tabular-nums">
              {artifacts.length}
            </span>
          </div>

          <button
            type="button"
            disabled={clearing || artifacts.length === 0}
            onClick={() => void handleClear()}
            className="inline-flex items-center gap-1 rounded-lg bg-ui-inset hover:bg-rose-500/15 border border-ui-subtle hover:border-rose-500/40 px-2 py-1 text-sm font-semibold text-ui-secondary hover:text-rose-500 dark:hover:text-rose-300 disabled:opacity-40 transition-colors duration-150"
          >
            <Trash2 className="w-4 h-4" />
            <span>{clearing ? "Clearing..." : "Clear"}</span>
          </button>
        </div>

        {artifacts.length === 0 ? (
          <div className="py-5 text-center text-sm text-ui-muted">
            Scan history is empty.
          </div>
        ) : (
          <div className="max-h-60 overflow-y-auto teyvat-scroll divide-y divide-ui-subtle">
            {artifacts.map((item) => {
              const isSelected = selectedArtifact?.id === item.id;
              const isDeleting = Boolean(deletingIds[item.id]);
              return (
                <div
                  key={item.id}
                  onClick={() => onSelectArtifact(item.id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectArtifact(item.id);
                    }
                  }}
                  className={`flex items-center justify-between gap-2 px-3.5 py-2 cursor-pointer transition-colors duration-150 ${
                    isSelected
                      ? "bg-ui-gold-soft"
                      : "hover:bg-ui-hover/60"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-sm font-semibold text-ui-primary">
                        {item.set}
                      </span>
                      <span className="shrink-0 text-xs font-bold text-ui-gold-text tabular-nums">
                        +{item.level}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-xs text-ui-muted truncate">
                      <span>{item.slot_label}</span>
                      <span>·</span>
                      <span className="truncate text-ui-secondary">
                        {item.main_stat}
                      </span>
                      {item.scanned_at && (
                        <>
                          <span>·</span>
                          <span className="tabular-nums">
                            {formatScannedTime(item.scanned_at)}
                          </span>
                        </>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0 tabular-nums">
                    <div className="text-right">
                      <div className="text-sm font-bold text-ui-gold-text">
                        CV {item.cv.toFixed(1)}
                      </div>
                      <div className="text-xs text-ui-secondary">
                        {item.rv_percent.toFixed(0)}% RV
                      </div>
                    </div>

                    <button
                      type="button"
                      disabled={isDeleting}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDelete(item.id);
                      }}
                      aria-label={`Delete scanned artifact ${item.set}`}
                      className="rounded p-1 text-ui-muted hover:text-rose-500 hover:bg-rose-500/10 disabled:opacity-40 transition-colors duration-150"
                    >
                      <Trash2 className="w-4 h-4" />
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
