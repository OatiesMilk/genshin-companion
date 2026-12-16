# Feature Map (`UI -> Backend -> Tests`)

Quick index mapping each user-facing feature to its UI components, backend endpoints/services, and automated tests. Read only the slice needed for your task.

| Feature | Frontend (`frontend/src/`) | Backend (`backend/app/`) | Tests |
| :--- | :--- | :--- | :--- |
| **Daily Notes & Onboarding** | `components/ResinPanel.tsx`, `components/WelcomeModal.tsx`, `lib/welcomeState.ts`, `lib/resin.ts` | `routers/notes.py`, `services/hoyolab.py` | `backend/tests/test_notes_and_ws.py`, `frontend/src/__tests__/welcomeAndDailyState.test.ts` |
| **Map & Passive Minimap Tracker** | `components/ExplorationMap.tsx`, `hooks/useExplorationMap.ts` | `routers/map.py`, `services/minimap_cv.py`, `services/map_pins.py`, `services/map_tiles.py`, `services/submaps.py`, `services/underground_floors.py`, `services/exploration_layers.py` | `backend/tests/test_map_tracker_and_pins.py` |
| **Ascension Planner (Characters & Weapons)** | `components/PlannerPanel.tsx` | `routers/planner.py`, `services/planner.py`, `services/ascension.py`, `services/weapon_ascension.py`, `services/material_spawns.py`, `services/schedule.py` | `backend/tests/test_planner_and_timers.py` |
| **Passive `F9` Artifact Scorer & GOOD v2** | `components/ArtifactPanel.tsx`, `hooks/useArtifacts.ts`, `lib/good.ts` | `routers/artifacts.py`, `services/ocr_scorer.py`, `services/good_export.py`, `services/hotkey.py` | `backend/tests/test_artifacts.py` |
| **Respawn Timers** | `components/TimersPanel.tsx` | `routers/timers.py`, `services/timers.py` | `backend/tests/test_planner_and_timers.py` |
| **Settings, Backup & Cookie Import** | `components/SettingsModal.tsx`, `components/Sidebar.tsx`, `lib/api.ts` | `routers/settings_backup.py`, `services/backup.py`, `security.py` | `backend/tests/test_settings_and_backup.py`, `backend/tests/test_security.py` |
| **1-Click In-App Updater** | `components/SettingsModal.tsx`, `lib/updater.ts` | `routers/health.py`, `services/updates.py`, `security.py`, `paths.py` | `backend/tests/test_updates.py`, `frontend/src/__tests__/updateStatus.test.ts` |
| **Windows Packaging, Tray & Uninstaller** | `frontend/dist` (bundled) | `backend/tray_launcher.py`, `backend/app/paths.py`, `packaging/installer.iss`, `packaging/build_release.ps1`, `.github/workflows/release-windows.yml` | `backend/tests/test_paths_and_packaging.py`, `backend/tests/test_safety_guardrails.py` |
