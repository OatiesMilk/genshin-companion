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
- `GET /api/planner/catalog` → Static domain/weapon/character catalog
- `GET /api/planner/roster` → User's owned characters from HoYoLAB (`genshin.py` read-only `get_genshin_characters`, cached 15–30 min, `autoauth=False`, offline mock roster in `MOCK_MODE=true`) merged with the full playable character catalog (`owned: bool`, `current_level`, `element`, `rarity`, `region`, `ascension_materials`)
- `POST /api/planner/calculate` → Pure calculation preview for a character's `current_level` (with `current_ascended` `80`/`80+` flag) → `target_level` (1–90) + `current_talents` → `target_talents` (`normal`, `skill`, `burst` 1–10), returning exact material requirements (core farmables + collapsible extras: gems, mob drops, Mora, Hero's Wit), estimated Resin, and `open_today` domain status
- `GET /api/planner/builds` | `POST /api/planner/builds` | `PATCH /api/planner/builds/{id}` | `DELETE /api/planner/builds/{id}` → Persisted Character Build Cards with per-material `owned_count` progress (`PATCH /api/planner/builds/{id}/materials/{material_key}`)
- `GET /api/planner/goals` | `POST /api/planner/goals` | `PATCH /api/planner/goals/{id}` | `DELETE /api/planner/goals/{id}` → Existing quick farming goals (preserved for backwards compatibility)
- `GET /api/timers` | `POST /api/timers` | `DELETE /api/timers/{id}` → Persisted Local Specialty (48h) & World Boss (3m) respawn timers (including grouped material timers synced from map node harvesting)
- `POST /api/artifacts/scan` → Triggers a single passive capture + OCR + score (also triggered by global hotkey `F9`)
- `GET /api/artifacts/history` → Recent scanned artifacts from SQLite
- `GET /api/artifacts/export/good` → Exports scanned artifacts in **GOOD v2** JSON format
- `GET /api/map/pins` | `POST /api/map/pins` | `PATCH /api/map/pins/{id}` → Local user pins / collected state / custom routes
- `GET /api/map/materials/{material_key}` → Calibrated spawn nodes for a Local Specialty or World Boss (from locally cached HoYoLAB `detail_v2` dataset) merged with per-node SQLite collected state & `respawn_at` (auto-uncollected once `respawn_at <= now`)
- `POST /api/map/materials/{material_key}/nodes/{node_id}/collect` (and `/uncollect`) → Marks a material node harvested with `respawn_at` (`+48h` for specialty, `+3m` for world boss), increments matching active Character Build Card material progress (`+1` specialty / boss drop), and creates/updates a single **grouped respawn timer** in `respawn_timers` counting down from the **first** harvested node in the run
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

### Milestone 4 — Smart Ascension Planner, Owned/Pre-Farm Roster & Map/Timer Sync
**Goal:** Upgrade the Farming Goals tab into a smart Character Ascension & Talent Planner with Owned vs. Pre-Farm roster support, automatic material calculation, calibrated "Show on Map" material overlays, and automatic 48h/3m grouped respawn timer + goal progress sync when harvesting nodes on Monitor 2.

**Locked Design Decisions (from Interview):**
1. **Scope:** Character Level / Ascension (`1–90` with `80` vs `80+` ascension toggle) **and** Talent Levels (`Normal / Skill / Burst`, e.g. `1/1/1 → 9/9/9`).
2. **Granularity:** Core farmables always visible on each Character Build Card (**Local Specialty, World Boss, Talent Books T2/T3/T4, Weekly Boss, Crowns** + estimated Resin + **Open Today** domain badge), with **Elemental Gems, Common Mob Drops, Mora & Hero's Wit** in a collapsible "Gems, Mob Drops, Mora & EXP" drawer inside the same card.
3. **Roster Mode:** **My Roster (Owned)** auto-loaded via read-only `genshin.py` (`get_genshin_characters`, cached 15–30 min, `autoauth=False`, offline mock roster in `MOCK_MODE=true`) pre-filling each owned character's current level, plus an **All / Pre-Farm** toggle for unowned characters (starting at Lv 1, 1/1/1).
4. **Show on Map:** Clicking **Show on Map** on a Local Specialty or World Boss activates a dedicated highlighted **Material Overlay** layer on Monitor 2's Leaflet map with a `"Farming: <Material> (X/Y remaining) [Clear]"` banner — keeping custom `map_pins` clean while persisting per-node collected state and `respawn_at` in SQLite (`material_node_states`).
5. **Grouped Respawn Timer & Auto-Uncollect:** Collecting a material node on the overlay sets its individual `respawn_at` (`+48h` for Local Specialties, `+3m` for World Bosses), increments matching active Character Build Card material progress, and creates/updates a **single grouped timer** per material in the Timers tab counting down from the **first** harvested node in the run (earliest respawn). Once any node's `respawn_at <= now`, it automatically reappears as uncollected on the map.
6. **Dataset:** Full playable Genshin roster (through Natlan & Nod-Krai/Snezhnaya) in local JSON + calibrated specialty/world-boss spawn coordinates fetched from HoYoLAB's public `detail_v2` map API via an offline-cacheable generator script (committed/cached locally so all unit tests and offline usage work with zero network calls).

**SQLite Additions (`backend/app/db.py`):**
- `character_builds` (`id`, `character_key`, `character_name`, `element`, `is_prefarm`, `current_level`, `current_ascended`, `target_level`, `normal_current`, `normal_target`, `skill_current`, `skill_target`, `burst_current`, `burst_target`, `progress_json`, `completed`, `created_at`, `updated_at`)
- `material_node_states` (`material_key`, `node_id`, `collected_at`, `respawn_at`, PRIMARY KEY `(material_key, node_id)`)
- `respawn_timers` extended (via safe idempotent `ALTER TABLE` migration if missing) with nullable `material_key TEXT` and `harvested_count INTEGER NOT NULL DEFAULT 1` so grouped timers merge cleanly without duplicating rows.

**Parallel Worker Split (for `/teamwork`):**
- **Worker 1 (Backend Data, Ascension Engine & API):**
  - Full playable character ascension/talent dataset (`backend/app/data/characters_full.json`) + standard Genshin ascension/talent cost tables (`backend/app/services/ascension.py`).
  - Calibrated specialty & world-boss spawn dataset (`backend/app/data/material_spawns.json`) + `backend/scripts/fetch_material_spawns.py` using `teyvat_meta.json` `detail_v2` transform.
  - Read-only `HoyolabService.get_roster()` (`autoauth=False`, 15–30 min cache, failure cooldown, offline mock roster).
  - Endpoints: `/api/planner/roster`, `/api/planner/calculate`, `/api/planner/builds` CRUD + material progress `PATCH`, `/api/map/materials/{material_key}` + node `/collect` & `/uncollect` with auto-uncollect on `respawn_at <= now`, build progress increment, and grouped first-harvest respawn timer sync.
  - Offline `pytest` suite covering ascension/talent math, 80 vs 80+ boundary, roster caching/mocking, material node collect/auto-uncollect, grouped timer first-harvest logic, and build progress sync + `ruff check .`.
- **Worker 2 (Frontend Smart Planner & Map Material Overlay):**
  - Mirror Pydantic schemas in `frontend/src/types/` and API helpers in `frontend/src/lib/api.ts`.
  - Upgrade `PlannerPanel.tsx`: Character Picker modal/form with **My Roster (Owned)** vs **All / Pre-Farm** toggle, search/element filter, auto-filled level for owned characters, `Current → Target` level + `80 / 80+` ascension toggle + `Normal / Skill / Burst` talent pickers, live material preview + estimated Resin.
  - Render **Character Build Cards** with core farmables visible (with `+/-` counters, **Open Today** badge, and **Show on Map** button on Specialties & World Bosses) + collapsible `"Gems, Mob Drops, Mora & EXP"` drawer.
  - Upgrade `MapCanvas.tsx` + `App.tsx`: Dedicated highlighted **Material Overlay** layer + top `"Farming: <Material> (X/Y remaining) [Clear]"` banner, click-to-collect/uncollect node popup synced to backend, auto-refreshing active Build Cards & Timers tab when a node is harvested, and grouped timer count badge in `TimersPanel.tsx`.
  - Frontend `vitest` tests + `npm run build` + `npm run lint`.

**Acceptance Criteria:**
- [ ] Selecting an owned character pre-fills its real level from HoYoLAB (or mock roster in `MOCK_MODE=true`); toggling **All / Pre-Farm** lets users plan any unowned character from Lv 1.
- [ ] Ascension + Talent calculation matches Genshin's exact official costs (including `80` vs `80+` boundary, T2/T3/T4 books, Weekly Boss drops, Crowns, Gems, Mob Drops, Mora, and Hero's Wit).
- [ ] Clicking **Show on Map** pans/highlights calibrated spawn nodes on Monitor 2 without polluting permanent `map_pins`, and shows a clearable banner.
- [ ] Marking a specialty/boss node collected updates the node's `respawn_at` (`48h`/`3m`), increments matching active Build Card progress, and creates/updates one grouped timer counting down from the **first** harvested node; expired nodes auto-reappear uncollected.
- [ ] 100% passive/read-only (`autoauth=False`, polite polling, zero secrets logged).
- [ ] Backend `pytest` + `ruff check .` and Frontend `npm run build` + `npm run lint` + `npm test` all pass offline.

---

### Milestone 5 — Smart Weapon Ascension Planner & Unified Build Hub
**Goal:** Bring the exact same Smart Ascension Planner experience from Characters to **4★ & 5★ Weapons** (`My Weapons (Equipped)` synced read-only from HoYoLAB + `All / Pre-Farm` toggle, exact Lv 1–90 ascension math with `80`/`80+` toggle, Resin estimate, Open Today badge, sliders) and unify **Characters | Weapons | Custom** into one clean Build Planner hub.

**Locked Design Decisions:**
1. **Weapon Scope:** Full 4★ & 5★ Weapon Ascension Planner (Lv 1–90 with `20/40/50/60/70/80` ascension boundary toggle, exact official Weapon Domain T2/T3/T4/T5 mats, Elite Mob Drops T2/T3/T4, Common Mob Drops T1/T2/T3, Mystic Enhancement Ore & Mora, estimated Resin, and **Open Today** domain badge).
2. **Owned vs. Pre-Farm:** **"My Weapons (Equipped)"** extracted directly from the existing cached `get_genshin_characters` HoYoLAB response (zero extra API calls, `autoauth=False`, pre-fills exact weapon level, refinement, and `equipped_by` character name; offline mock equipped weapons in `MOCK_MODE=true`), plus **"All / Pre-Farm"** toggle for unequipped or upcoming weapons (starting at Lv 1).
3. **Unified Farming Tab:** Clean filter pills **`All | Characters | Weapons | Custom`** inside the Build Planner card (replacing the old separate Legacy Quick Weapon section while preserving `/api/planner/goals` for Custom Goals & M1–M4 backwards compatibility).
4. **Material UX:** Core Weapon Domain mats (T2/T3/T4/T5) always visible with sliders, Max button, and click-to-type exact counts; Elite Drops, Common Drops, Mystic Enhancement Ore, and Mora in a collapsible drawer inside the Weapon Build Card.

**REST & SQLite Additions:**
- SQLite table `weapon_builds` (`id`, `weapon_key`, `weapon_name`, `weapon_type`, `rarity`, `is_prefarm`, `equipped_by`, `current_level`, `current_ascended`, `target_level`, `progress_json`, `completed`, `created_at`, `updated_at`)
- `GET /api/planner/weapons/roster` → Equipped weapons from cached HoYoLAB roster merged with full 4★ & 5★ weapon catalog (`owned`, `current_level`, `refinement`, `equipped_by`, `domain_name`, `open_days`, `open_today`)
- `POST /api/planner/weapons/calculate` → Exact 4★/5★ weapon ascension calculation (`core_materials` = Domain T2–T5, `extra_materials` = Elite Drops T2–T4, Common Drops T1–T3, Mystic Enhancement Ore, Mora, `estimated_resin`, `open_today`)
- `GET /api/planner/weapons/builds` | `POST /api/planner/weapons/builds` | `PATCH /api/planner/weapons/builds/{id}` | `PATCH /api/planner/weapons/builds/{id}/materials/{material_key}` | `DELETE /api/planner/weapons/builds/{id}`

---

## 4. Post-MVP / Future Ideas (Out of Scope for M1–M5)
- Active Team Cheat Sheet (ER targets & rotations)
- Enka.Network UID showcase auto-import
- Session Resin & drop log
