# HoYoLAB Real-Time Notes (`hoyolab.py`)

Read this doc when modifying `backend/app/services/hoyolab.py`, `backend/app/routers/notes.py`, or `frontend/src/components/ResinPanel.tsx`.

## Invariants
- **Strictly read-only:** Always pass `autoauth=False` to `client.get_genshin_notes(uid, autoauth=False)` so `genshin.py` never mutates HoYoLAB account settings.
- **Polite polling & failure cooldown:** Enforce `LIVE_MIN_CACHE_TTL_SECONDS` (`300s`) via `_last_attempt_at` inside `self._lock` even after failed upstream requests.
- **Zero secret leaks:** HoYoLAB cookies (`ltuid`, `ltoken`, `ltuid_v2`, `ltoken_v2`, `ltmid_v2`) must use `SecretStr`, stay in `.env` (gitignored), and pass through `settings.sanitize_text()` before any logging.
- **Expedition character names:** Live HoYoLAB v2 expedition icon URLs often use 32-char hex hashes (e.g., `db95c5527a3b0f1a59743180e531be63.png`) instead of `UI_AvatarIcon_Side_<Name>.png`. Never display raw hashes—fall back cleanly to `Expedition #{idx}`.
- **Offline tests:** All `pytest` runs must work offline (`MOCK_MODE=true` or injected offline `HoyolabService` with `_env_file=None`).

## Built-in sign-in on Windows

Welcome and Settings call `POST /api/settings/sign-in` with only the storage preference. The backend starts one private WebView2 window at a time. It uses a temporary profile and accepts a session only after the user selects **Connect** inside the window. The helper sends only the selected HoYoLAB session fields over a private inherited pipe. The dashboard receives the same masked settings response as Firefox import.

The window closes after five minutes or when the initiating client disconnects. The dashboard supplies a fresh UUID in the `attempt_id` query parameter. Cancel, modal close and page exit also send `POST /api/settings/sign-in/cancel` with that ID because a development proxy can keep the original request alive. Cancellation waits for the matching helper to close before retry.

A concurrent credential or Remember change invalidates a pending sign-in or browser import with HTTP 409. Firefox skips malformed pairs using the same ID and token checks as manual paste. The helper blocks external windows, so use Firefox import or manual paste for providers that require them. The app never asks for a password.

Run `powershell -ExecutionPolicy Bypass -File packaging/build_signin.ps1` to build and test the native helper. The release build runs this automatically. The SDK is cached in `build/webview-sdk`. Test the session lifecycle offline with `backend/tests/test_hoyolab_signin.py` and the two dialogs with `frontend/src/__tests__/WelcomeModal.dom.test.tsx`.

For the optional online smoke test, run `backend\.venv\Scripts\python.exe packaging/tests/smoke_signin.py` after building the helper. It opens the public site in a fresh private window, checks the page and privacy settings, sends a synthetic session over the pipe and closes automatically. No account is needed.
