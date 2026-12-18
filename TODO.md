# TODO — Genshin Companion (Live Testing Follow-Ups)

## Open Backlog

When adding a new live-testing issue here, include:
1. Observed symptom and Monitor/Resolution context.
2. Expected passive behavior and acceptance check.

## Completed

### 3. Monitor 2 Readability — Done
- Comfortable defaults to 12px metadata, 14px primary labels, 16px inline icons, 20px card icons and 36px expedition portraits. Daily metrics are larger and counters use tabular numerals.
- Settings saves Compact, Comfortable or Large in this browser. Verified the 65/35 map and sidebar split, dashboard tabs, planner sliders and map controls in Chromium at 1920×1080 and 2560×1440.

### 2. Non-Developer-Friendly Manual Cookie Paste UX — Done
- Settings and Welcome recommend 1-Click Browser Import. A collapsible Chrome and Edge guide links to HoYoLAB and explains how to paste sign-in info privately. Incomplete pastes show retry instructions and cannot overwrite a working connection.
- All six checks passed. Verified both modals in Chromium with synthetic sign-in data.

### 1. Planner Build Priority Reordering & Collapsible Cards — Done
- Reorder character, weapon and custom goal cards by dragging or using the keyboard. The browser remembers their order across reloads.
- Collapse cards independently to keep progress and status visible. Expanding a card restores its controls.
