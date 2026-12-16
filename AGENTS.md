# AGENTS.md — Genshin Companion (Dual-Monitor Dashboard)

Shared engineering, safety, and multi-agent workflow rules for **Antigravity (Gemini)** and **ChatGPT / Codex**.

---

## 1. Non-Negotiable Safety Guardrails (Anti-Cheat & ToS)

This app MUST remain **100% passive and read-only**:
1. **NO memory reading or process attachment** — Never read `GenshinImpact.exe` process memory or enumerate internal game structures.
2. **NO DLL injection or DirectX/Vulkan overlay hooking** — The UI runs exclusively in a standard browser window on Monitor 2.
3. **NO simulated keyboard/mouse inputs or macros** — Never auto-click, auto-scroll inventory, auto-pickup, or send synthetic input to the game. Artifact scanning is triggered manually by a user hotkey (`F9`) and only *reads* the screen passively.
4. **NO game file modifications or network/packet MITM proxies.**
5. **Polite HoYoLAB API polling** — Poll Real-Time Notes via `genshin.py` at most once every 5–10 minutes (with local countdown interpolation in between). Never log, print, or commit HoYoLAB cookies (`ltuid`, `ltoken`, `ltmid_v2`, etc.).

---

## 2. Subsystem Docs (Read Only What You Need)

Keep context lean—read only the subsystem doc relevant to your current task:
- **Feature Map (UI -> Backend -> Tests):** `docs/feature-map.md`
- **HoYoLAB Notes / Resin / Expeditions:** `docs/hoyolab-notes.md`
- **Live Artifact Scorer (`F9` OCR / GOOD v2):** `docs/artifact-ocr.md`
- **Exploration Map & Minimap CV:** `docs/minimap-cv.md`
- **Active Live-Testing Backlog:** `TODO.md`

---

## 3. Tech Stack & Repo Layout

- **Backend:** Python 3.11, FastAPI, Uvicorn, Pydantic v2, SQLite (via `aiosqlite` or SQLAlchemy async), `genshin.py`, `mss` (passive screen capture), OpenCV / RapidOCR (or PaddleOCR/Tesseract) for CV & OCR.
- **Frontend:** React 18+, TypeScript (strict), Vite, Tailwind CSS, Leaflet (for Milestone 3 map).
- **Target Game Display (Monitor 1):** 16:9 (`1920x1080`, `2560x1440`, `3840x2160`), Borderless Windowed, English UI. Always express screen-capture crops as **relative % coordinates** of the Monitor 1 frame.
- **Target Dashboard Display (Monitor 2):** Landscape **Map-First Split** (~65% left interactive map canvas, ~35% collapsible right sidebar), Dark Teyvat-inspired HUD (deep slate/navy surfaces, subtle gold/elemental accents, tabular numerals).

```text
D:\Genshin Companion\
├── AGENTS.md
├── PLAN.md
├── .env.example          # Template for HoYoLAB cookies & settings (NEVER commit .env)
├── backend/
│   ├── app/
│   │   ├── main.py       # FastAPI app + WebSocket hub
│   │   ├── config.py     # Settings & env loading (with MOCK_MODE toggle)
│   │   ├── db.py         # Local SQLite setup & migrations
│   │   ├── routers/      # REST endpoints (notes, planner, artifacts, map)
│   │   ├── services/     # hoyolab.py, planner.py, ocr_scorer.py, minimap_cv.py
│   │   └── data/         # Static JSON datasets (domains, characters, build weights)
│   ├── tests/            # pytest unit & API tests (MUST pass offline in MOCK_MODE)
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── components/   # Layout, MapCanvas, Sidebar, ResinPanel, ArtifactPanel
    │   ├── hooks/        # useWebSocket, useNotes, useArtifacts
    │   ├── types/        # Shared TS interfaces matching backend Pydantic schemas
    │   └── lib/          # API client, GOOD JSON export helpers
    ├── package.json
    └── vite.config.ts
```

---

## 3. Deterministic Pre-Review Gates (Required Before Review or Commit)

Every builder agent MUST run and pass the single-command gate locally before handing off a diff to a reviewer:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/check.ps1
```

This runs cleanly offline in `MOCK_MODE=true` and enforces:
- **Backend:** `ruff check .` (including `FIX` comment rules) and full `pytest` (including `test_safety_guardrails.py` for passive ToS guardrails, cookie-logging checks, and `CREATE_NO_WINDOW` rules).
- **Frontend:** `npm run build` (`tsc --noEmit` + Vite), `npm run lint` (`--max-warnings=0` + `no-warning-comments`), and `npm test` (Vitest).
- **Repo Hygiene:** `git diff --check`.

---

## 4. Multi-Agent Workflow (Antigravity + ChatGPT/Codex)

- Follow `PLAN.md` one milestone at a time (**M1 → M2 → M3**). Do not start M2/M3 scope during M1.
- Keep parallel workers on **disjoint folders** (`backend/` vs `frontend/` vs `backend/app/data/`) bound to the shared API contract in `PLAN.md`.
- **Cross-Model Review (Acceptance Criteria + Real-World Blockers):**
  - Reviewers inspect only `git diff`, `.agent-handoff/HANDOFF.md`, `PLAN.md`, and directly touched files.
  - **Primary gate = Acceptance Criteria (Real-World P0/P1 only):** Only concrete **P0/P1 blockers** reproducible against real app/browser/API inputs (crashes/500s, ToS/safety violations, leaked secrets, data corruption, broken types/tests, missing wiring) trigger a fix round.
  - **Non-Blocking (`APPROVE` with notes):** Style/naming nits, optional refactors, and synthetic-only/impossible-schema edge cases that real upstream inputs cannot produce must NOT trigger another loop.
  - **Soft Escalation Cap (2 rounds + 1 optional verification stamp):** Allow up to 2 automatic review-fix rounds (plus 1 focused verification check if Round 2 left only a small, uncontested fix). If a blocker is still open or disputed after that, **pause and escalate to the user** to decide (ship, narrow criteria, or run one more round) rather than looping indefinitely.
  - **Shared Handoff Channel (gitignored):** Builders write compact handoffs (with explicit Acceptance Criteria) to `.agent-handoff/HANDOFF.md`; reviewers write full verdicts to `.agent-handoff/REVIEW.md`.
- **Code > Prose (Every P1 Becomes a Permanent Check):** Every real-world P0/P1 fix from review must include a deterministic regression test, reusable safe helper (e.g., `require_local_action` in `backend/app/security.py`), or lint rule so the same class of bug cannot recur.
- **Verification-First Handoffs:** `.agent-handoff/HANDOFF.md` must include actual `scripts/check.ps1` results and concrete runtime/DOM verification evidence, not just "build passed."
- **Comments, Markdown & Phase Discipline:** Avoid narrating or workaround comments (keep only non-obvious "why" comments), never add drive-by root `.md` files (enforced by `test_safety_guardrails.py`), and pause for external ChatGPT/Codex code review after each phase before committing.
- **No intermediate commits** until a phase passes deterministic checks and review approval.
