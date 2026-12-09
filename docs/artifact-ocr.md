# Live Artifact Scorer (`ocr_scorer.py`, `hotkey.py`, `good_export.py`)

Read this doc when modifying artifact capture, RapidOCR, scoring, GOOD v2 export, or `ArtifactPanel.tsx`.

## Invariants
- **100% passive trigger:** Manual `F9` Win32 `RegisterHotKey` or dashboard **Scan Now** button only. Zero input simulation or auto-scrolling.
- **Origin guard:** `POST /api/artifacts/scan` rejects untrusted browser `Origin` and `Sec-Fetch-Site: cross-site` with HTTP `403` before capturing Monitor 1.
- **Pre-lock capture:** Capture Monitor 1 / decode payload in `prepare_scan_input_sync` *before* acquiring `scan_lock` so overlapping triggers capture distinct frames.
- **Sub-1.5s first-scan latency:** `RapidOCR(use_cls=False, intra_op_num_threads=4, inter_op_num_threads=1, rec_batch_num=1)` with 3 fixed `text_rec` width buckets (`256`, `512`, `896`) and `warm_ocr_engine()` called during FastAPI lifespan on normalized `1024px` card height.
- **Strict validation:** Reject unresolved set names (`Unknown Set`), missing level badges (`level_idx == -1`), unreadable rarity, or incomplete substats for `(rarity, level)` with HTTP `422` before saving or broadcasting.
- **Star-shape rarity:** Preserve 1★–5★ artifacts; visual star detector requires concave 5-pointed star contours (`solidity 0.35–0.78`) and rejects ambiguous multi-row detections.
