# TODO — Genshin Companion (Live Testing Follow-Ups)

Real-world issues spotted during live testing on Monitor 1 + Monitor 2 to tackle next:

- [x] **1. Update & properly calibrate the Teyvat map (include latest regions: Natlan & Snezhnaya)**
  - Downloaded latest HoYoLAB `detail_v2` `36864 × 32768` (`N3`, 288 tiles) into `backend/data/user/map/teyvat.png` (`4096 × 4096`, covering Mondstadt through Natlan & Snezhnaya/Nod-Krai) and calibrated all 17 starter pins to exact `detail_v2` coordinates (`origin: [24207, 16411]`).

- [x] **2. Fix Expedition names showing hash strings instead of character names / `Expedition #N`**
  - Fixed in `backend/app/services/hoyolab.py`: rejects 16+ char hex hashes and numeric slugs, checks `exp.character.name`, and falls back cleanly to `Expedition #N`. Covered by unit test.

- [x] **3. Calibrate real-time minimap character tracking (`minimap_cv.py`)**
  - Empirically calibrated against a live 16:9 Mondstadt Main Gate screenshot: `cx=0.090, cy=0.124, half=0.090`, full `4096×4096` `ReferenceMap` (`coarse_scale=0.5`, `minimap_world_span=112.0`), 3-channel BGR NaN-safe matching (`82.9%` confidence, `33ms` local tracking), and passive Win32 client-rect capture for both windowed (`1600×900`) and fullscreen 16:9.
