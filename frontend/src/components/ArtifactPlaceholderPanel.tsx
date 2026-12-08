import {
  FileJson,
  Keyboard,
  ScanLine,
  Sparkles,
  Trophy,
} from "lucide-react";

const PLANNED_CAPABILITIES = [
  {
    icon: Keyboard,
    title: "F9 Passive Monitor 1 Capture",
    detail:
      "Single-frame mss screen read of relative 16:9 artifact panel crops — zero memory hooks or simulated inputs.",
  },
  {
    icon: ScanLine,
    title: "English OCR Stat Parsing",
    detail:
      "Extracts set name, slot, level, main stat, and all four substats automatically in under 1.5 seconds.",
  },
  {
    icon: Sparkles,
    title: "CV, RV% & Projected +20",
    detail:
      "Computes current Crit Value, Roll Value %, and projected +20 potential range with roll quality badges.",
  },
  {
    icon: Trophy,
    title: "Top-3 Character Matches",
    detail:
      "Ranks best-fit characters using curated build weights and saves scan history to local SQLite.",
  },
  {
    icon: FileJson,
    title: "GOOD v2 JSON Export",
    detail:
      "One-click export compatible with Genshin Optimizer and external build planners.",
  },
];

export function ArtifactPlaceholderPanel() {
  return (
    <div className="space-y-4">
      <div className="rounded-xl bg-[#161F30] border border-[#1E293B] p-4 shadow-lg">
        <div className="flex items-center justify-between gap-2 mb-2">
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-[#D4AF37]/10 border border-[#D4AF37]/30 text-[11px] font-semibold uppercase tracking-wider text-[#F0C75E]">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Milestone 2 Preview</span>
          </div>
          <span className="text-[11px] font-mono text-slate-400 px-2 py-0.5 rounded bg-[#111827] border border-[#1E293B]">
            Hotkey: F9
          </span>
        </div>

        <h3 className="text-sm font-semibold text-slate-100">
          Live Artifact Scorer (Coming in Milestone 2)
        </h3>
        <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
          Milestone 1 ships the Monitor 2 dashboard shell, Real-Time Notes,
          Farming Planner, and Timers. Passive OCR artifact scoring will activate
          here in Milestone 2.
        </p>
      </div>

      <div className="space-y-2.5">
        {PLANNED_CAPABILITIES.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.title}
              className="flex items-start gap-3 rounded-xl bg-[#111827] border border-[#1E293B] p-3.5"
            >
              <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#161F30] border border-[#2D3B55] text-[#F0C75E]">
                <Icon className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <h4 className="text-xs font-semibold text-slate-200">
                  {item.title}
                </h4>
                <p className="mt-0.5 text-[11px] leading-relaxed text-slate-400">
                  {item.detail}
                </p>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
