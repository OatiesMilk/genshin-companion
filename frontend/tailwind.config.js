/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        teyvat: {
          base: "#0B101B",
          surface: "#111827",
          card: "#161F30",
          elevated: "#1C263B",
          border: "#1E293B",
          "border-bright": "#2D3B55",
          gold: "#D4AF37",
          "gold-bright": "#F0C75E",
          text: "#E2E8F0",
          muted: "#94A3B8",
          dim: "#64748B",
        },
        element: {
          anemo: "#74C2A8",
          geo: "#FAB632",
          electro: "#AF8EC1",
          dendro: "#A5C83B",
          hydro: "#4CC2F1",
          pyro: "#EF7938",
          cryo: "#9FD6E3",
        },
      },
      fontFamily: {
        sans: [
          "Inter",
          "Segoe UI",
          "system-ui",
          "-apple-system",
          "sans-serif",
        ],
        mono: [
          "JetBrains Mono",
          "Cascadia Code",
          "Consolas",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};
