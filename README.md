# Genshin Companion

A **100% passive, read-only** dual-monitor companion dashboard for Genshin Impact on Windows 10/11.

- **Monitor 1 (Game):** 16:9 Borderless Windowed, English UI
- **Monitor 2 (Companion):** Map-first interactive dashboard running in a clean standalone app window & system tray

![Genshin Companion dual-monitor dashboard showing the interactive Teyvat exploration map alongside the Daily & Resin sidebar](docs/screenshots/dashboard-map-daily.jpg)

---

## Download (Windows 10/11 64-bit)

Download from **[GitHub Releases (Latest)](https://github.com/OatiesMilk/genshin-companion/releases/latest)**:

| File | Best For | Where Progress Is Saved |
| :--- | :--- | :--- |
| **`GenshinCompanion-Setup-x.y.z.exe`** *(Recommended)* | Standard Windows installer (no admin prompt needed, Start Menu shortcut, clean upgrades) | `%LOCALAPPDATA%\GenshinCompanion\` |
| **`GenshinCompanion-x.y.z-windows-portable.zip`** | Portable use without installing (unzip anywhere and run `GenshinCompanion.exe`) | `data\` inside the unzipped folder (`portable.txt`) |

> **First-Run Windows SmartScreen Note:** Because the `.exe` is not yet commercially code-signed, Windows may show *"Windows protected your PC"* on first launch. Click **More info → Run anyway**. Every release binary is built transparently from source by GitHub Actions and includes `SHA256SUMS.txt` for checksum verification.

---

## Features

- **Interactive Map & Passive Minimap Tracking:**
  - Full Teyvat map, sub-maps (*Enkanomiya*, *The Chasm: Underground Mines*, *Sea of Bygone Eras*, *Ancient Sacred Mountain*), and underground floor overlays.
  - Real-time passive minimap matching (`minimap_cv`), custom pins, route ordering, and exploration layer tracking (Waypoints, Domains, Oculi, Shrines, Chests).
- **Character & Weapon Ascension Planner:**
  - Tracks ascension, talent, and weapon material requirements with live server-time daily domain availability, HoYoLAB roster sync, and map material spawn overlays.
- **Passive Artifact Scorer (`F9`):**
  - Captures Monitor 1 passively on hotkey (`F9`), scores artifacts via local OCR (`CV` / `RV%` + build weights), stores history, and exports GOOD v2 JSON.
- **Real-Time HoYoLAB Notes & Timers:**
  - Resin recovery countdowns, Daily Commissions, Realm Currency, Parametric Transformer, Expeditions, and local specialty/boss respawn timers.
  - **Connect HoYoLAB** opens the official site in a private Windows WebView2 window. Sign in there, then select **Connect** at the top to share the session with Companion. Closing the window cancels sign-in.
  - Companion forgets the session when you quit unless you enable **Remember on this PC**. Saved sessions use Windows user encryption. Use **Disconnect** in Settings to remove the saved session.
  - If you need a third-party login popup or the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) is unavailable, use **Firefox 1-Click Import** or **Paste sign-in info manually**.
- **Backup & Updates:**
  - 1-click JSON export/restore for all local progress and an in-app **App Updates** checker (`Settings & Backup`).

---

## Safety & Privacy

Genshin Companion is built strictly around passive, read-only principles:
1. **No memory reading or process attachment** to `GenshinImpact.exe`.
2. **No DLL injection or DirectX/Vulkan overlay hooking.**
3. **No macros or synthetic keyboard/mouse inputs.**
4. **No game file modifications or packet MITM proxies.**
5. **Local-first privacy:** Your database, pins, builds, and optional HoYoLAB cookies stay on your own machine—never uploaded to any third-party server.

---

## Updating to Newer Versions

- The app checks GitHub Releases politely in the background and shows a gold dot on **Settings & Backup → App Updates** when a new version is available.
- **Installer users:** Open **Settings & Backup → App Updates**, click **Download & Update**, and once SHA-256 verification finishes click **Restart & Install** to update in-place cleanly (or run a newer `GenshinCompanion-Setup-x.y.z.exe` directly). Your pins, builds, timers, and settings in `%LOCALAPPDATA%\GenshinCompanion\` are preserved automatically.
- **Portable users:** Download the latest `GenshinCompanion-x.y.z-windows-portable.zip` and copy your `data\` folder over to the new unzipped release (or use **Progress Backup & Restore** JSON export/import).

---

## Uninstalling

- **Installer users:** Open Windows **Settings → Apps → Installed Apps → Genshin Companion → Uninstall** (or run **Start Menu → Genshin Companion → Uninstall Genshin Companion**). The uninstaller closes any running tray app cleanly and asks whether you also want to remove `%LOCALAPPDATA%\GenshinCompanion\` so nothing is left behind.
- **Portable users:** Right-click the Genshin Companion system tray icon → **Quit**, then delete the unzipped folder (no registry entries or `%LOCALAPPDATA%` files are created).

---

<details>
<summary><strong>Local Development (Developers Only — not needed to use the app)</strong></summary>

**Requirements:** Python 3.11+, Node.js 20+, Windows x64 with .NET Framework 4.8 and the Microsoft Edge WebView2 Runtime for built-in sign-in.

```powershell
# Build the private sign-in helper once and after changes to its C# source.
# The first build downloads a checksum-pinned Microsoft WebView2 SDK from NuGet.
powershell -ExecutionPolicy Bypass -File packaging/build_signin.ps1

# 1. Backend
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest

# 2. Frontend
cd ..\frontend
npm ci
npm run build
npm test
```

See [packaging/RELEASE.md](packaging/RELEASE.md) for local installer builds and GitHub Release tagging.

</details>
