# Releasing Genshin Companion for Windows

## 1. Create Your GitHub Repository
1. Create a new GitHub repository (for example, `yourname/genshin-companion`).
2. Add the remote and push `master`:
   ```powershell
   git remote add origin https://github.com/yourname/genshin-companion.git
   git push -u origin master
   ```
3. To enable the in-app update checker, set `GITHUB_REPO=yourname/genshin-companion` in `.env` (or in `backend/app/config.py` before tagging a public release).

## 2. Build Locally on Windows
Build the self-contained bundle, portable `.zip` (with `portable.txt`), `SHA256SUMS.txt`, and `Setup.exe` (when Inno Setup 6 is installed), then run the automated executable smoke test:
```powershell
powershell -ExecutionPolicy Bypass -File packaging/build_release.ps1 -InstallPyInstaller -SmokeTest
```
Outputs are written to `release/`.

## 3. Automated GitHub Releases (Installer + Portable `.zip`)
1. Bump `APP_VERSION` in `backend/app/paths.py` (e.g. `"0.4.0"`).
2. Commit and push a matching semver tag:
   ```powershell
   git tag v0.4.0
   git push origin v0.4.0
   ```
3. GitHub Actions (`.github/workflows/release-windows.yml`) runs offline backend + frontend checks, builds both `GenshinCompanion-Setup-<version>.exe` (via Inno Setup 6) and `GenshinCompanion-<version>-windows-portable.zip`, smoke-tests the `.exe`, and publishes the GitHub Release.
