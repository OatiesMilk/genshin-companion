import { useState } from "react";
import {
  AlertTriangle,
  Download,
  History,
  Keyboard,
  ScanLine,
  Sparkles,
  Trash2,
  Trophy,
} from "lucide-react";
import type {
  ArtifactSourceMode,
  RollTier,
  ScannedArtifact,
} from "../types/api";

interface ArtifactPanelProps {
  artifacts: ScannedArtifact[];
  selectedArtifact: ScannedArtifact | null;
  loading: boolean;
  scanning: boolean;
  exporting: boolean;
  error: string | null;
  hotkeyLabel: string;
  onSelectArtifact: (artifactId: number) => void;
  onScanNow: () => Promise<ScannedArtifact | null>;
  onDeleteArtifact: (artifactId: number) => Promise<void>;
  onClearHistory: () => Promise<void>;
  onExportGood: () => Promise<void>;
}

const ROLL_TIER_STYLES: Record<RollTier, { label: string; className: string }> = {
  max: {
    label: "max",
    className: "bg-[#D4AF37]/20 border-[#D4AF37]/50 text-[#F0C75E]",
  },
  high: {
    label: "high",
    className: "bg-emerald-500/15 border-emerald-500/40 text-emerald-300",
  },
  mid: {
    label: "mid",
    className: "bg-sky-500/15 border-sky-500/40 text-sky-300",
  },
  low: {
    label: "low",
    className: "bg-slate-700/40 border-slate-600/60 text-slate-400",
  },
};

const SOURCE_MODE_STYLES: Record<ArtifactSourceMode, string> = {
  ocr: "bg-emerald-500/15 border-emerald-500/35 text-emerald-300",
  fixture: "bg-[#4CC2F1]/15 border-[#4CC2F1]/35 text-[#4CC2F1]",
  mock: "bg-[#D4AF37]/15 border-[#D4AF37]/40 text-[#F0C75E]",
};

const ELEMENT_BADGE_STYLES: Record<string, string> = {
  Pyro: "bg-[#EF7938]/15 border-[#EF7938]/40 text-[#EF7938]",
  Hydro: "bg-[#4CC2F1]/15 border-[#4CC2F1]/40 text-[#4CC2F1]",
  Electro: "bg-[#AF8EC1]/15 border-[#AF8EC1]/40 text-[#AF8EC1]",
  Cryo: "bg-cyan-400/15 border-cyan-400/40 text-cyan-200",
  Dendro: "bg-[#A5C83B]/15 border-[#A5C83B]/40 text-[#A5C83B]",
  Anemo: "bg-teal-400/15 border-teal-400/40 text-teal-300",
  Geo: "bg-[#D4AF37]/15 border-[#D4AF37]/40 text-[#F0C75E]",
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

  const handleDelete = async (artifactId: number) => {
    setDeletingIds((prev) => ({ ...prev, [artifactId]: true }));
    try {
      await onDeleteArtifact(artifactId);
    } finally {
      setDeletingIds((prev) => ({ ...prev, [artifactId]: false }));
    }
  };

  const handleClear = async () => {
    if (clearing || artifacts.length === 0) return;
    setClearing(true);
    try {
      await onClearHistory();
    } finally {
      setClearing(false);
    }
  };

  return (
    <div className="space-y-3">
      {/* Header Bar */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3 shadow-lg space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-200">
            <Sparkles className="w-3.5 h-3.5 text-[#F0C75E]" />
            <span>Artifact Scorer</span>
          </div>
          <span className="inline-flex items-center gap-1 rounded-md bg-[#111827] border border-[#1E293B] px-2 py-0.5 text-[11px] font-mono text-[#F0C75E]">
            <Keyboard className="w-3 h-3 text-[#D4AF37]" />
            <span>Hotkey: {hotkeyLabel}</span>
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={scanning}
            onClick={() => void onScanNow()}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#D4AF37] hover:bg-[#F0C75E] disabled:opacity-60 px-3 py-2 text-xs font-bold text-[#0B101B] transition-colors"
          >
            <ScanLine
              className={`w-3.5 h-3.5 ${scanning ? "animate-pulse" : ""}`}
            />
            <span>{scanning ? "Scanning..." : "Scan Now"}</span>
          </button>

          <button
            type="button"
            disabled={exporting || artifacts.length === 0}
            onClick={() => void onExportGood()}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#111827] hover:bg-[#1C263B] border border-[#D4AF37]/40 disabled:opacity-50 px-3 py-2 text-xs font-semibold text-[#F0C75E] transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            <span>{exporting ? "Exporting..." : "Export GOOD JSON"}</span>
          </button>
        </div>
      </div>

      {/* Dedicated Artifact Error Banner */}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl bg-rose-500/10 border border-rose-500/35 px-3 py-2.5 text-xs text-rose-200"
        >
          <AlertTriangle className="w-4 h-4 shrink-0 text-rose-400 mt-0.5" />
          <span className="leading-relaxed">{error}</span>
        </div>
      )}

      {/* Main Scanned Artifact Card */}
      {loading && artifacts.length === 0 ? (
        <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-4 animate-pulse space-y-3">
          <div className="h-4 w-44 bg-[#1E293B] rounded" />
          <div className="h-10 w-full bg-[#1E293B] rounded" />
          <div className="space-y-2">
            <div className="h-7 w-full bg-[#1E293B] rounded" />
            <div className="h-7 w-full bg-[#1E293B] rounded" />
            <div className="h-7 w-full bg-[#1E293B] rounded" />
          </div>
        </div>
      ) : !selectedArtifact ? (
        <div className="rounded-xl bg-[#161F30] border border-dashed border-[#1E293B] p-5 text-center space-y-2">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-[#111827] border border-[#D4AF37]/30 text-[#F0C75E]">
            <ScanLine className="w-5 h-5" />
          </div>
          <h3 className="text-xs font-semibold text-slate-200">
            No Scanned Artifacts Yet
          </h3>
          <p className="text-[11px] leading-relaxed text-slate-400">
            Open an artifact card on Monitor 1 and press{" "}
            <span className="font-mono font-semibold text-[#F0C75E]">
              {hotkeyLabel}
            </span>{" "}
            or click <span className="font-semibold text-slate-200">Scan Now</span>.
          </p>
        </div>
      ) : (
        <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5 shadow-lg space-y-3">
          {/* Artifact Identity + CV/RV Badges */}
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="rounded bg-[#D4AF37]/15 border border-[#D4AF37]/40 px-1.5 py-0.5 text-[10px] font-bold text-[#F0C75E] tabular-nums">
                  {selectedArtifact.rarity}★
                </span>
                <span className="rounded bg-[#111827] border border-[#1E293B] px-1.5 py-0.5 text-[10px] font-bold text-slate-200 tabular-nums">
                  +{selectedArtifact.level}
                </span>
                <span className="text-[11px] font-medium text-slate-400 truncate">
                  {selectedArtifact.slot_label}
                </span>
                <span
                  className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
                    SOURCE_MODE_STYLES[selectedArtifact.source_mode]
                  }`}
                >
                  {selectedArtifact.source_mode}
                </span>
              </div>
              <h3 className="mt-1 text-sm font-bold text-slate-100 leading-snug">
                {selectedArtifact.set}
              </h3>
            </div>

            <div className="flex flex-col items-end gap-1 shrink-0 tabular-nums">
              <span className="rounded-md bg-[#D4AF37]/15 border border-[#D4AF37]/45 px-2 py-0.5 text-xs font-bold text-[#F0C75E]">
                CV {selectedArtifact.cv.toFixed(1)}
              </span>
              <span className="rounded-md bg-[#4CC2F1]/15 border border-[#4CC2F1]/40 px-2 py-0.5 text-[11px] font-bold text-[#4CC2F1]">
                RV {selectedArtifact.rv_percent.toFixed(1)}%
              </span>
            </div>
          </div>

          {/* Main Stat Highlight */}
          <div className="flex items-center justify-between rounded-lg bg-[#111827] border border-[#D4AF37]/30 px-3 py-2">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Main Stat
              </div>
              <div className="text-xs font-semibold text-slate-100">
                {selectedArtifact.main_stat}
              </div>
            </div>
            <div className="text-base font-bold text-[#F0C75E] tabular-nums">
              {formatStatValue(
                selectedArtifact.main_stat_value,
                selectedArtifact.main_stat_is_percent
              )}
            </div>
          </div>

          {/* Substats List */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <span>Substats ({selectedArtifact.substats.length})</span>
              <span>Rolls · Tier · RV%</span>
            </div>

            {selectedArtifact.substats.length === 0 ? (
              <div className="rounded-lg bg-[#111827] border border-[#1E293B] px-3 py-2 text-[11px] text-slate-500">
                No substats detected.
              </div>
            ) : (
              <div className="space-y-1.5">
                {selectedArtifact.substats.map((sub) => {
                  const tier = ROLL_TIER_STYLES[sub.roll_tier];
                  return (
                    <div
                      key={sub.key}
                      className="flex items-center justify-between gap-2 rounded-lg bg-[#111827] border border-[#1E293B] px-2.5 py-1.5"
                    >
                      <div className="min-w-0 flex items-center gap-2">
                        <span className="truncate text-xs font-medium text-slate-200">
                          {sub.label}
                        </span>
                        <span className="text-xs font-bold text-slate-100 tabular-nums shrink-0">
                          +{formatStatValue(sub.value, sub.is_percent)}
                        </span>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0 tabular-nums">
                        <span className="rounded bg-[#161F30] border border-[#1E293B] px-1.5 py-0.5 text-[10px] font-semibold text-slate-300">
                          ×{sub.estimated_rolls}
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase ${tier.className}`}
                        >
                          {tier.label}
                        </span>
                        <span className="w-14 text-right text-[11px] font-semibold text-slate-300">
                          {sub.rv_percent.toFixed(1)}%
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Projected +20 Range Box */}
          <div className="rounded-lg bg-[#111827] border border-[#1E293B] p-2.5 space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Projected +20 Potential
              </span>
              {selectedArtifact.level >= 20 && (
                <span className="text-[10px] font-semibold text-emerald-400">
                  Max Level Reached
                </span>
              )}
            </div>
            <div className="grid grid-cols-2 gap-2 tabular-nums">
              <div className="rounded bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5">
                <div className="text-[10px] text-slate-400">Projected CV</div>
                <div className="text-xs font-bold text-[#F0C75E]">
                  {selectedArtifact.projected_min_cv.toFixed(1)} –{" "}
                  {selectedArtifact.projected_max_cv.toFixed(1)}
                </div>
                <div className="text-[10px] text-slate-400">
                  Avg {selectedArtifact.projected_avg_cv.toFixed(1)}
                </div>
              </div>

              <div className="rounded bg-[#161F30] border border-[#1E293B] px-2.5 py-1.5">
                <div className="text-[10px] text-slate-400">Projected RV%</div>
                <div className="text-xs font-bold text-[#4CC2F1]">
                  {selectedArtifact.projected_min_rv.toFixed(1)}% –{" "}
                  {selectedArtifact.projected_max_rv.toFixed(1)}%
                </div>
                <div className="text-[10px] text-slate-400">
                  Current {selectedArtifact.rv_percent.toFixed(1)}%
                </div>
              </div>
            </div>
          </div>

          {/* Top-3 Character Matches */}
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <Trophy className="w-3.5 h-3.5 text-[#D4AF37]" />
              <span>Top Character Matches</span>
            </div>

            {selectedArtifact.top_characters.length === 0 ? (
              <div className="rounded-lg bg-[#111827] border border-[#1E293B] px-3 py-2 text-[11px] text-slate-500">
                No matching character builds found.
              </div>
            ) : (
              <div className="space-y-1.5">
                {selectedArtifact.top_characters.map((match, idx) => {
                  const elementStyle =
                    ELEMENT_BADGE_STYLES[match.element] ??
                    "bg-slate-700/40 border-slate-600 text-slate-300";
                  return (
                    <div
                      key={`${match.name}-${idx}`}
                      className="rounded-lg bg-[#111827] border border-[#1E293B] px-2.5 py-2 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="text-[10px] font-bold text-slate-500 tabular-nums">
                            #{idx + 1}
                          </span>
                          <span className="truncate text-xs font-semibold text-slate-100">
                            {match.name}
                          </span>
                          <span
                            className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${elementStyle}`}
                          >
                            {match.element}
                          </span>
                        </div>
                        <span className="shrink-0 text-xs font-bold text-[#F0C75E] tabular-nums">
                          {match.score.toFixed(1)}
                        </span>
                      </div>

                      {match.reasons.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {match.reasons.map((reason, rIdx) => (
                            <span
                              key={`${reason}-${rIdx}`}
                              className="rounded bg-[#161F30] border border-[#1E293B] px-1.5 py-0.5 text-[10px] text-slate-300"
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
        </div>
      )}

      {/* Session History List */}
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-3.5 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-[#D4AF37]" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Session History
            </h3>
            <span className="rounded-full bg-[#111827] border border-[#1E293B] px-2 py-0.5 text-[10px] font-semibold text-slate-400 tabular-nums">
              {artifacts.length}
            </span>
          </div>

          <button
            type="button"
            disabled={clearing || artifacts.length === 0}
            onClick={() => void handleClear()}
            className="inline-flex items-center gap-1 rounded-lg bg-[#111827] hover:bg-rose-500/15 border border-[#1E293B] hover:border-rose-500/40 px-2 py-1 text-[10px] font-semibold text-slate-400 hover:text-rose-300 disabled:opacity-40 transition-colors"
          >
            <Trash2 className="w-3 h-3" />
            <span>{clearing ? "Clearing..." : "Clear"}</span>
          </button>
        </div>

        {artifacts.length === 0 ? (
          <div className="rounded-lg bg-[#111827] border border-dashed border-[#1E293B] py-4 text-center text-[11px] text-slate-500">
            Scan history is empty.
          </div>
        ) : (
          <div className="max-h-60 overflow-y-auto teyvat-scroll space-y-1.5 pr-0.5">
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
                  className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 cursor-pointer transition-colors ${
                    isSelected
                      ? "bg-[#1C263B] border-[#D4AF37]/60"
                      : "bg-[#111827] border-[#1E293B] hover:border-slate-600"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-xs font-semibold text-slate-100">
                        {item.set}
                      </span>
                      <span className="shrink-0 text-[10px] font-bold text-[#F0C75E] tabular-nums">
                        +{item.level}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-[10px] text-slate-400 truncate">
                      <span>{item.slot_label}</span>
                      <span>·</span>
                      <span className="truncate text-slate-300">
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
                      <div className="text-[11px] font-bold text-[#F0C75E]">
                        CV {item.cv.toFixed(1)}
                      </div>
                      <div className="text-[10px] text-[#4CC2F1]">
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
                      className="rounded p-1 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 disabled:opacity-40 transition-colors"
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
