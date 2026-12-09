# Auto-Tracking Exploration Map (`minimap_cv.py`, `map_pins.py`, `ExplorationMap.tsx`)

Read this doc when modifying minimap CV tracking, reference maps, Leaflet overlays, or `map_pins`.

## Invariants
- **Shared 1:1 coordinate contract:** Backend `ReferenceMap` maps world `[-4096, +4096]` linearly across image dimensions; Frontend `ExplorationMap.tsx` renders `/api/map/reference` over exact `MAP_BOUNDS` (`[-256, -256]` to `[+256, +256]`, `MAP_SCALE = 1/16`). Never use padded `MAX_BOUNDS` (`±288`) for the image overlay.
- **No silent live fallback:** In live mode (`MOCK_MODE=false`), missing/unreadable `MAP_REFERENCE_PATH` must return HTTP `503` on `/api/map/tracker/start` instead of falling back to the synthetic atlas.
- **Stale / lost-fix state:** Absent matches (`conf <= 0.0`) are always rejected regardless of `MAP_CONFIDENCE_THRESHOLD`. After `LOST_FIX_REJECTED_FRAMES` (3) consecutive rejections, mark `fix_lost=True` and `last_position.stale=True` (`confidence=0.0`) and dim the HUD/arrow until a valid fix recovers.
- **Origin guard:** `/api/map/tracker/start` and `/api/map/tracker/stop` reject untrusted `Origin` / `Sec-Fetch-Site: cross-site` with HTTP `403`.
- **High-Res Reference Map & Masking:**
  - Generate/refresh the latest local `6144×6144` `N2` (`1/4` scale) Teyvat reference map with:
    `backend\.venv\Scripts\python.exe backend\scripts\fetch_teyvat_map.py --tier N2 --size 6144`
  - `ReferenceMap.from_settings()` preserves up to `6144×6144` for local fine matching while keeping `coarse_bgr` bounded at `~2048×2048` for fast global teleport re-lock.
  - `_build_ui_icon_free_mask()` combines the circular terrain ring with dark shop-icon masking and `_build_camera_cone_mask()` (masking only the bright inner radial cyan camera-FOV wedge `r ∈ [10%, 36%]` while preserving outer lakes/oceans).
  - City-zoom local fallback searches `(0.38, 0.44, 0.52)` scales around `prev_world_pos` when Genshin automatically zooms the minimap ~2× inside cities.
  - Requires Genshin minimap orientation = **Fixed (North-Locked)**.
