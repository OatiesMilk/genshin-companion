# TODO — Genshin Companion (Live Testing Follow-Ups)

Real-world issues spotted during live testing on Monitor 1 + Monitor 2 to tackle next:

- [x] **1. Update & properly calibrate the Teyvat map (include latest regions: Natlan & Snezhnaya)**
  - Downloaded latest HoYoLAB `detail_v2` `36864 × 32768` (`N3`, 288 tiles) into `backend/data/user/map/teyvat.png` (`4096 × 4096`, covering Mondstadt through Natlan & Snezhnaya/Nod-Krai) and calibrated all 17 starter pins to exact `detail_v2` coordinates (`origin: [24207, 16411]`).

- [x] **2. Fix Expedition names showing hash strings instead of character names / `Expedition #N`**
  - Fixed in `backend/app/services/hoyolab.py`: rejects 16+ char hex hashes and numeric slugs, checks `exp.character.name`, and falls back cleanly to `Expedition #N`. Covered by unit test.

- [ ] **3. Calibrate real-time minimap character tracking (`minimap_cv.py`)**
  - Live player position is not synced accurately with the real in-game minimap yet.
  - Capture a few real Monitor 1 16:9 in-game minimap screenshots at known waypoints, verify the exact relative minimap ROI crop (`cx, cy, radius`), tune `minimap_world_span` / template scale against the updated Teyvat reference map, and verify live arrow alignment & heading in-game.
