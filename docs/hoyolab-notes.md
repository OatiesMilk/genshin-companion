# HoYoLAB Real-Time Notes (`hoyolab.py`)

Read this doc when modifying `backend/app/services/hoyolab.py`, `backend/app/routers/notes.py`, or `frontend/src/components/ResinPanel.tsx`.

## Invariants
- **Strictly read-only:** Always pass `autoauth=False` to `client.get_genshin_notes(uid, autoauth=False)` so `genshin.py` never mutates HoYoLAB account settings.
- **Polite polling & failure cooldown:** Enforce `LIVE_MIN_CACHE_TTL_SECONDS` (`300s`) via `_last_attempt_at` inside `self._lock` even after failed upstream requests.
- **Zero secret leaks:** HoYoLAB cookies (`ltuid`, `ltoken`, `ltuid_v2`, `ltoken_v2`, `ltmid_v2`) must use `SecretStr`, stay in `.env` (gitignored), and pass through `settings.sanitize_text()` before any logging.
- **Expedition character names:** Live HoYoLAB v2 expedition icon URLs often use 32-char hex hashes (e.g., `db95c5527a3b0f1a59743180e531be63.png`) instead of `UI_AvatarIcon_Side_<Name>.png`. Never display raw hashes—fall back cleanly to `Expedition #{idx}`.
- **Offline tests:** All `pytest` runs must work offline (`MOCK_MODE=true` or injected offline `HoyolabService` with `_env_file=None`).
