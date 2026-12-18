# TODO — Genshin Companion (Live Testing Follow-Ups)

## Open Backlog

### 5. Phase 2 — Manual Underground Floor Lock & Passive Full-Map (`M`) Quick-Sync (`minimap_cv.py`, `ExplorationMap.tsx`)
- **Manual floor lock:** Add `POST /api/map/tracker/floor-lock` (`floor_id | null`) and a padlock toggle in the Underground Floor HUD so players can lock CV tracking onto a specific cave floor (e.g. dense Snezhnaya caverns) until unlocked.
- **Passive `M`-Map quick-sync:** Add passive fullscreen map (`M`) CV matching (triggered automatically on minimap disappearance or via manual sync) with strict confidence gating (`>= 0.78`) to snap position and active floor cleanly.

### 6. Phase 3 — Windows HDR Capture Handling (`minimap_cv.py`, `ocr_scorer.py`, `SettingsModal.tsx`)
- **HDR display compensation:** Add an `HDR_MODE` setting (`auto` / `on` / `off`) with read-only Windows HDR detection (`DISPLAYCONFIG_GET_ADVANCED_COLOR_INFO`) and highlight roll-off / contrast normalization before minimap CV matching and `F9` artifact OCR.

### 7. Phase 4 — Single-Monitor Floating Overlay Mode (`overlay.py`, `tray_launcher.py`, `SettingsModal.tsx`)
- **Desktop-only OS Always-on-Top window:** Allow toggling the standalone Edge/Chrome `--app` window into a compact Always-on-Top (`HWND_TOPMOST`) floating overlay with adjustable opacity (75%–100%) and remembered docked position—zero DLL injection, DirectX hooks, or low-level keyboard hooks.
- **Pop / Hide hotkey & self-occlusion guard:** Register a passive Windows `RegisterHotKey` toggle (default **`F10`**, customizable) + System Tray controls to pop/hide the overlay while tracking continues, plus automatic CV pause if the overlay overlaps the top-left minimap crop box.

When adding a new live-testing issue here, include:
1. Observed symptom and Monitor/Resolution context.
2. Expected passive behavior and acceptance check.

## Completed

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
