import { Compass, MapPin, Radar, ShieldCheck } from "lucide-react";

interface MapPlaceholderProps {
  serverDay?: string;
  serverTimezone?: string;
  sidebarCollapsed: boolean;
}

export function MapPlaceholder({
  serverDay,
  serverTimezone,
  sidebarCollapsed,
}: MapPlaceholderProps) {
  return (
    <section
      aria-label="Teyvat Exploration Map Placeholder"
      className="relative flex-1 h-full overflow-hidden bg-[#0B101B] select-none transition-all duration-300"
    >
      {/* Subtle layered radial glow & topographic SVG grid */}
      <div
        className="absolute inset-0 pointer-events-none"
        style={{
          background:
            "radial-gradient(circle at 45% 42%, rgba(212, 175, 55, 0.08) 0%, rgba(76, 194, 241, 0.04) 38%, rgba(11, 16, 27, 0.96) 78%)",
        }}
      />

      <svg
        className="absolute inset-0 w-full h-full opacity-25 pointer-events-none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <defs>
          <pattern
            id="teyvat-minor-grid"
            width="40"
            height="40"
            patternUnits="userSpaceOnUse"
          >
            <path
              d="M 40 0 L 0 0 0 40"
              fill="none"
              stroke="#1E293B"
              strokeWidth="0.75"
            />
          </pattern>
          <pattern
            id="teyvat-major-grid"
            width="200"
            height="200"
            patternUnits="userSpaceOnUse"
          >
            <rect width="200" height="200" fill="url(#teyvat-minor-grid)" />
            <path
              d="M 200 0 L 0 0 0 200"
              fill="none"
              stroke="#2D3B55"
              strokeWidth="1.25"
            />
          </pattern>
        </defs>
        <rect width="100%" height="100%" fill="url(#teyvat-major-grid)" />

        {/* Subtle topographic contour rings */}
        <g
          fill="none"
          stroke="#D4AF37"
          strokeOpacity="0.14"
          strokeDasharray="6 6"
        >
          <ellipse cx="48%" cy="48%" rx="180" ry="130" />
          <ellipse cx="48%" cy="48%" rx="310" ry="225" />
          <ellipse cx="48%" cy="48%" rx="460" ry="340" />
        </g>
      </svg>

      {/* Top-left coordinate & passive mode HUD badge */}
      <div className="relative z-10 flex items-center justify-between px-6 pt-5">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-[#111827]/90 border border-[#1E293B] shadow-lg backdrop-blur-sm">
            <Compass className="w-4 h-4 text-[#D4AF37]" />
            <span className="text-xs font-semibold tracking-wider uppercase text-[#F0C75E]">
              Teyvat Cartography Canvas
            </span>
          </div>
          <div className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg bg-[#111827]/80 border border-[#1E293B] text-xs text-slate-400 tabular-nums">
            <MapPin className="w-3.5 h-3.5 text-[#4CC2F1]" />
            <span>Coords: 0.00, 0.00</span>
            <span className="text-slate-600">|</span>
            <span>
              Server {serverTimezone ?? "UTC+8"}
              {serverDay ? ` · ${serverDay}` : ""}
            </span>
          </div>
        </div>

        <div
          className={`hidden md:flex items-center gap-2 px-3 py-1.5 rounded-lg bg-[#111827]/80 border border-[#1E293B] text-xs text-slate-400 ${
            sidebarCollapsed ? "mr-36" : ""
          }`}
        >
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
          <span>Passive Read-Only Monitor 2 HUD</span>
        </div>
      </div>

      {/* Center SVG Compass Rose + Milestone 3 Ready Notice */}
      <div className="relative z-10 flex flex-col items-center justify-center h-[calc(100%-96px)] px-8 text-center">
        <div className="relative flex items-center justify-center mb-6">
          <div className="absolute w-44 h-44 rounded-full bg-[#D4AF37]/5 border border-[#D4AF37]/20" />
          <div className="absolute w-56 h-56 rounded-full border border-dashed border-[#2D3B55]/60" />

          <svg
            viewBox="0 0 160 160"
            className="w-36 h-36 drop-shadow-[0_0_24px_rgba(212,175,55,0.16)]"
            aria-hidden="true"
          >
            <circle
              cx="80"
              cy="80"
              r="62"
              fill="#111827"
              fillOpacity="0.85"
              stroke="#D4AF37"
              strokeOpacity="0.45"
              strokeWidth="1.5"
            />
            <circle
              cx="80"
              cy="80"
              r="46"
              fill="none"
              stroke="#2D3B55"
              strokeWidth="1"
            />
            {/* Cardinal needles */}
            <polygon
              points="80,14 87,73 80,80 73,73"
              fill="#F0C75E"
              fillOpacity="0.92"
            />
            <polygon
              points="80,146 87,87 80,80 73,87"
              fill="#64748B"
              fillOpacity="0.7"
            />
            <polygon
              points="146,80 87,87 80,80 87,73"
              fill="#94A3B8"
              fillOpacity="0.65"
            />
            <polygon
              points="14,80 73,87 80,80 73,73"
              fill="#94A3B8"
              fillOpacity="0.65"
            />
            {/* Diagonal star points */}
            <polygon
              points="118,42 86,74 80,80 74,74"
              fill="#4CC2F1"
              fillOpacity="0.35"
            />
            <circle
              cx="80"
              cy="80"
              r="6"
              fill="#0B101B"
              stroke="#F0C75E"
              strokeWidth="2"
            />
            <text
              x="80"
              y="11"
              textAnchor="middle"
              fill="#F0C75E"
              fontSize="9"
              fontWeight="700"
            >
              N
            </text>
          </svg>
        </div>

        <div className="max-w-lg rounded-2xl bg-[#111827]/90 border border-[#1E293B] px-6 py-5 shadow-2xl backdrop-blur-md">
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-[#D4AF37]/10 border border-[#D4AF37]/30 text-[11px] font-semibold uppercase tracking-wider text-[#F0C75E] mb-3">
            <Radar className="w-3.5 h-3.5" />
            <span>Map Viewport Reserved</span>
          </div>

          <h2 className="text-base font-semibold text-slate-100 tracking-tight">
            Milestone 3 — Self-Hosted Exploration Map &amp; Passive Minimap
            Tracker Ready
          </h2>
          <p className="mt-2 text-xs leading-relaxed text-slate-400">
            This 65% primary canvas expands to 100% when the right sidebar is
            collapsed. In Milestone 3, self-hosted Teyvat Leaflet tiles, local
            pin routing, and passive Monitor 1 minimap tracking will mount here.
          </p>

          <div className="mt-4 flex flex-wrap items-center justify-center gap-2 text-[11px] text-slate-400">
            <span className="px-2.5 py-1 rounded-md bg-[#161F30] border border-[#1E293B]">
              100% Passive Window
            </span>
            <span className="px-2.5 py-1 rounded-md bg-[#161F30] border border-[#1E293B]">
              Zero Memory Reads
            </span>
            <span className="px-2.5 py-1 rounded-md bg-[#161F30] border border-[#1E293B] tabular-nums">
              Layout: {sidebarCollapsed ? "100% Expanded" : "65% / 35% Split"}
            </span>
          </div>
        </div>
      </div>

      {/* Bottom subtle region bar */}
      <div className="absolute bottom-4 left-6 right-6 z-10 flex items-center justify-between text-[11px] text-slate-500 pointer-events-none">
        <span>Regions: Mondstadt · Liyue · Inazuma · Sumeru · Fontaine · Natlan</span>
        <span className="tabular-nums">M1 Shell Active</span>
      </div>
    </section>
  );
}
