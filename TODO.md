# TODO — Genshin Companion (Live Testing Follow-Ups)

## Open Backlog

When adding a new live-testing issue here, include:
1. Observed symptom and Monitor/Resolution context.
2. Expected passive behavior and acceptance check.

## Completed

### 7. Phase 4 — Single-Monitor Floating Overlay Mode — Done
- Enable Floating overlay from the Windows tray or Settings in live mode. The standalone Edge or Chrome window remembers its dock. F10 shows or hides it by default. Tracking pauses automatically if the overlay covers the minimap.

### 6. Phase 3 — Windows HDR Capture Handling — Done
- Settings saves Auto, On or Off for HDR capture compensation. Auto checks Windows Advanced Color for the capture display. Map tracking and manual artifact scans share the same contrast curve.

### 5. Phase 2 — Manual Underground Floor Lock & Passive Full-Map — Done
- Lock a locally cached cave from Layers & Filters. Use Sync M with the live tracker running and the full map centered on the player arrow. Weak and ambiguous fixes are rejected.

### 4. Phase 1 — Auto HoYoLAB Map Version Sync — Done
- Added passive HoYoLAB `map/info?map_id=2` (`map_version`) check and 1-click atomic sync service (`backend/app/services/map_sync.py`) + endpoints (`GET /api/map/assets/status`, `POST /api/map/assets/sync`), updating `teyvat.png`, `teyvat_meta.json`, `exploration_layers.json`, and `underground/floors.json` via `.tmp` swaps and hot-reloading `MinimapTrackerService`.
- Added startup background check in `App.tsx`, **Map Data Updates** UI & sync progress polling in `SettingsModal.tsx`, Sidebar gear dot, `"Map Update"` HUD pill in `ExplorationMap.tsx`, and cache-busted tile/reference/layer refresh via `mapAssetRevision` + `refreshMapAssets`.
- Verified offline via `backend/tests/test_map_sync.py`, `frontend/src/__tests__/mapAssetsSync.dom.test.tsx`, and `scripts/check.ps1`.

### 3. Monitor 2 Readability — Done
- Comfortable defaults to 12px metadata, 14px primary labels, 16px inline icons, 20px card icons and 36px expedition portraits. Daily metrics are larger and counters use tabular numerals.
- Settings saves Compact, Comfortable or Large in this browser. Verified the 65/35 map and sidebar split, dashboard tabs, planner sliders and map controls in Chromium at 1920×1080 and 2560×1440.

### 2. Non-Developer-Friendly Manual Cookie Paste UX — Done
- Settings and Welcome recommend 1-Click Browser Import. A collapsible Chrome and Edge guide links to HoYoLAB and explains how to paste sign-in info privately. Incomplete pastes show retry instructions and cannot overwrite a working connection.
- All six checks passed. Verified both modals in Chromium with synthetic sign-in data.

### 1. Planner Build Priority Reordering & Collapsible Cards — Done
- Reorder character, weapon and custom goal cards by dragging or using the keyboard. The browser remembers their order across reloads.
- Collapse cards independently to keep progress and status visible. Expanding a card restores its controls.
