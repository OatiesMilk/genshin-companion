# TODO — Genshin Companion (Live Testing Follow-Ups)

Real-world issues spotted during live testing on Monitor 1 + Monitor 2 to tackle next:

- [ ] **1. Update & properly calibrate the Teyvat map (include latest regions: Natlan & Snezhnaya)**
  - The current `backend/data/user/map/teyvat.png` fetched from HoYoLAB's legacy `map_id=2` slice list is outdated (missing Natlan and Snezhnaya).
  - Fetch/build the latest full Teyvat map (or multi-zoom XYZ tile pack) covering all current regions, and calibrate `MAP_BOUNDS`, `origin`, and seeded pins accurately to the new map's exact coordinate system.

- [ ] **2. Fix Expedition names showing hash strings instead of character names / `Expedition #N`**
  - Live HoYoLAB API expedition icon URLs now use 32-character hex hashes (e.g., `db95c5527a3b0f1a59743180e531be63`) instead of `UI_AvatarIcon_Side_<Name>.png`.
  - Update `backend/app/services/hoyolab.py` (`_map_genshin_notes`) to detect hex hashes and fall back cleanly to `Expedition #N` (or map known icon/character metadata cleanly) instead of displaying raw hashes.

- [ ] **3. Calibrate real-time minimap character tracking (`minimap_cv.py`)**
  - Live player position is not synced accurately with the real in-game minimap yet.
  - Capture a few real Monitor 1 16:9 in-game minimap screenshots at known waypoints, verify the exact relative minimap ROI crop (`cx, cy, radius`), tune `minimap_world_span` / template scale against the updated Teyvat reference map, and verify live arrow alignment & heading in-game.
