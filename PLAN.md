# PLAN.md — Genshin Companion (Dual-Monitor Dashboard)

## 1. Project Overview & Locked Decisions

A **100% passive, read-only** dual-monitor companion dashboard for Genshin Impact.

| Area | Locked Decision |
| :--- | :--- |
| **Monitor 1 (Game)** | 16:9 (1080p / 1440p / 4K), Borderless Windowed, English UI, relative `%` capture coordinates |
| **Monitor 2 (Dashboard)** | Landscape **Map-First Split** (~65% left map canvas, ~35% collapsible right sidebar) |
| **Visual Theme** | Dark Teyvat-inspired HUD (deep slate/navy surfaces, subtle gold/elemental accents, tabular numbers) |
| **Backend** | Python 3.11 + FastAPI + WebSockets + local SQLite + `.env` for HoYoLAB cookies |
| **Frontend** | React + TypeScript (Vite + Tailwind CSS) + Leaflet (self-hosted map) |
| **Safety** | Strictly passive screen capture (`mss`) + HoYoLAB web API (`genshin.py`). Zero memory reading, DLL injection, overlays, or input simulation. |
| **Testing** | Built-in `MOCK_MODE=true` + fixture screenshots so all tests run offline without cookies or the game open |

---

## 2. Shared API & WebSocket Contract

All backend responses use Pydantic v2 models; frontend mirrors them in `frontend/src/types/`.

### REST Endpoints
- `GET /api/health` → `{ status, mock_mode, active_modules }`
- `GET /api/notes` → Live (or mocked) HoYoLAB Real-Time Notes:
  - `current_resin`, `max_resin`, `resin_recovery_seconds`, `completed_commissions`, `max_commissions`, `realm_currency`, `max_realm_currency`, `parametric_transformer_ready`, `expeditions[]`, `fetched_at`
- `GET /api/planner/today` → Today's open talent & weapon domains (server-day aware) + user's active farming goals
- `GET /api/planner/goals` | `POST /api/planner/goals` | `PATCH /api/planner/goals/{id}` | `DELETE /api/planner/goals/{id}`
- `GET /api/timers` | `POST /api/timers` | `DELETE /api/timers/{id}` → Persisted quick-start Local Specialty (48h) & World Boss (3m) respawn timers
- `POST /api/artifacts/scan` → Triggers a single passive capture + OCR + score (also triggered by global hotkey `F9`)
- `GET /api/artifacts/history` → Recent scanned artifacts from SQLite
- `GET /api/artifacts/export/good` → Exports scanned artifacts in **GOOD v2** JSON format
- `GET /api/map/pins` | `POST /api/map/pins` | `PATCH /api/map/pins/{id}` → Local user pins / collected state / custom routes
- `POST /api/map/tracker/start` | `POST /api/map/tracker/stop` → Start/stop passive minimap CV loop

### WebSocket (`ws://localhost:8000/ws`)
Server pushes typed JSON envelopes:
```json
{ "type": "notes_update", "payload": { ... } }
{ "type": "artifact_scanned", "payload": { "id": 1, "set": "...", "main_stat": "...", "level": 20, "substats": [...], "cv": 38.4, "rv_percent": 620.0, "projected_max_cv": 38.4, "top_characters": [...] } }
{ "type": "player_position", "payload": { "x": 1234.5, "y": -567.8, "angle": 90.0, "confidence": 0.92, "region": "teyvat" } }
```

---

## 3. Milestones

### Milestone 1 — Dashboard Shell + Live Resin, Farming Planner & Timers
**Goal:** Working local web app on Monitor 2 with the full split layout, live HoYoLAB notes (plus Mock Mode), daily domain/material farming planner, and reset/respawn timers backed by SQLite.

**Parallel Worker Split (for `/teamwork`):**
- **Worker 1 (Backend):** FastAPI scaffold, SQLite schema (`farming_goals`, `respawn_timers`), `genshin.py` service with 5–10 min cache + `MOCK_MODE`, static dataset of talent/weapon domain schedules + curated character/weapon material map, REST endpoints (notes, planner, timers) + WebSocket push, `pytest` suite.
- **Worker 2 (Frontend):** Vite + React + TS + Tailwind scaffold, Dark Teyvat HUD theme, Landscape Map-First Split shell (65% map placeholder ready for M3 + 35% collapsible right sidebar with tab switcher for Resin/Farming, Artifact Scorer, and Timers), Resin bar with client-side 1s tick interpolation, Commissions/Expeditions/Teapot summary, Today's Open Domains + Goal Picker CRUD, and Timers tab (Daily/Weekly Server Reset + Parametric Transformer countdowns + quick-start 48h Local Specialty & 3m World Boss respawn timers).

**Acceptance Criteria:**
- [ ] Backend starts cleanly with `MOCK_MODE=true` (no cookies required) and with real `.env` cookies when provided.
- [ ] Frontend renders the 65/35 split layout cleanly at 1920x1080 on Monitor 2, with collapsible sidebar.
- [ ] Resin timer and Daily/Weekly Reset + Parametric Transformer countdowns tick smoothly client-side and update via WebSocket without page reload.
- [ ] Users can add/check off/delete character & weapon farming goals and start/clear 48h Local Specialty & 3m World Boss respawn timers persisted in SQLite.
- [ ] `pytest` and `npm run build` pass with zero errors.

---

### Milestone 2 — Live Artifact Scorer (Hotkey `F9` Passive OCR)
**Goal:** Press `F9` while viewing an artifact on Monitor 1 → Monitor 2 instantly shows parsed stats, CV, RV%, projected +20 potential, Top-3 matching characters, and saves to SQLite with GOOD JSON export.

**Parallel Worker Split:**
- **Worker 1 (Backend CV/OCR & Scoring):** Passive `mss` capture of Monitor 1 relative 16:9 artifact panel region, OCR pipeline (English), stat parser, Crit Value (CV) + Roll Value (RV%) + projected +20 calculator, curated character build-weight table for Top-3 matching, SQLite `scanned_artifacts` table, GOOD v2 JSON exporter, configurable global hotkey listener (`F9`), offline `pytest` suite using fixture screenshots.
- **Worker 2 (Frontend Artifact Panel):** Artifact Scorer sidebar tab showing live WebSocket scan card (set, slot, level, main stat, substats with roll quality indicators, CV/RV% badges, projected +20 range, Top-3 character matches), manual "Scan Now" button, scrollable session history, and "Export GOOD JSON" download button.

**Acceptance Criteria:**
- [ ] Pressing `F9` (or clicking "Scan Now") captures Monitor 1 passively and pushes the scored artifact to Monitor 2 in `< 1.5s`.
- [ ] Zero simulated inputs or process hooks.
- [ ] Unit tests verify parser, CV/RV% math, character matching, and valid GOOD JSON output offline.
- [ ] `pytest` and `npm run build` pass with zero errors.

---

### Milestone 3 — Auto-Tracking Exploration Map (Self-Hosted Leaflet + Passive Minimap CV)
**Goal:** Replace the left 65% map placeholder with a self-hosted Leaflet Teyvat map that smoothly tracks your live `(x, y, angle)` from Monitor 1's minimap and supports local pin/route tracking.

**Parallel Worker Split:**
- **Worker 1 (Backend Minimap CV):** Passive `mss` capture of Monitor 1 relative 16:9 minimap circle, OpenCV template/feature matching (or `cvAutoTrack` wrapper) with smoothing & confidence threshold, WebSocket `player_position` stream (throttled ~5–10 Hz), SQLite `map_pins` CRUD.
- **Worker 2 (Frontend Leaflet Map):** Self-hosted Leaflet map canvas with Teyvat tile layer, live rotating player arrow + optional "Auto-Follow" toggle, layer/category pin filters, click-to-mark collected pins persisted to backend, and tracker Start/Stop + confidence indicator in the map HUD.

**Acceptance Criteria:**
- [ ] Self-hosted Leaflet map pans/zooms smoothly at 60fps in the left 65% canvas.
- [ ] Tracker Start/Stop works cleanly; when running, `player_position` updates move and rotate the arrow on Monitor 2.
- [ ] Pin states persist in SQLite across refreshes.
- [ ] Offline tests validate coordinate transforms, smoothing, and pin CRUD; `pytest` and `npm run build` pass.

---

## 4. Post-MVP / Future Ideas (Out of Scope for M1–M3)
- Active Team Cheat Sheet (ER targets & rotations)
- Enka.Network UID showcase auto-import
- Session Resin & drop log
