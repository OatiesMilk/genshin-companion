# Auto-Tracking Exploration Map (`minimap_cv.py`, `map_pins.py`, `ExplorationMap.tsx`)

Read this doc when modifying minimap CV tracking, reference maps, Leaflet overlays, or `map_pins`.

## Invariants
- **Shared 1:1 coordinate contract:** Backend `ReferenceMap` maps world `[-4096, +4096]` linearly across image dimensions; Frontend `ExplorationMap.tsx` renders `/api/map/reference` over exact `MAP_BOUNDS` (`[-256, -256]` to `[+256, +256]`, `MAP_SCALE = 1/16`). Never use padded `MAX_BOUNDS` (`±288`) for the image overlay.
- **No silent live fallback:** In live mode (`MOCK_MODE=false`), missing/unreadable `MAP_REFERENCE_PATH` must return HTTP `503` on `/api/map/tracker/start` instead of falling back to the synthetic atlas.
- **Stale / lost-fix state:** Absent matches (`conf <= 0.0`) are always rejected regardless of `MAP_CONFIDENCE_THRESHOLD`. After `LOST_FIX_REJECTED_FRAMES` (3) consecutive rejections, mark `fix_lost=True` and `last_position.stale=True` (`confidence=0.0`) and dim the HUD/arrow until a valid fix recovers.
- **Origin guard:** `/api/map/tracker/start` and `/api/map/tracker/stop` reject untrusted `Origin` / `Sec-Fetch-Site: cross-site` with HTTP `403`.
- **TeyvatGPS-style calibration roadmap:**
  1. Require Genshin minimap orientation = **Fixed (North-Locked)**.
  2. Keep high-res local search windows around the last position instead of crushing the reference map to `1024×1024`.
  3. Use known Waypoint / Statue / Domain coordinates for fast teleport re-lock.
