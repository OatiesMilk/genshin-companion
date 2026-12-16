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

## 4. Windows Code Signing & SmartScreen

### Why SmartScreen Warns on Unsigned Releases
Windows Defender SmartScreen evaluates both binary reputation and Authenticode publisher identity. Unsigned `.exe` installers and PyInstaller executables lack a verifiable publisher signature, so Windows typically shows *"Windows protected your PC"* until enough users manually bypass the prompt. Signing release binaries with a publicly trusted Authenticode certificate (plus an RFC 3161 timestamp) binds each build to a verified publisher identity and allows reputation to carry across releases or resolve immediately depending on the certificate type.

### Practical Code Signing Options & Eligibility
- **SignPath Foundation (Free for Open Source):** Provides free Authenticode signing for qualifying open-source projects (OSI-approved license, public repository, reproducible builds from GitHub Actions, and SignPath project/maintainer review). Private keys remain inside SignPath's HSM and signing is triggered asynchronously or via their GitHub Actions integration.
- **Certum Open Source Code Signing:** Offers discounted open-source code signing certificates after maintainer identity verification. Private keys are protected via hardware token or Certum SimplySign cloud HSM rather than plain CI environment files.
- **Azure Trusted Signing (Microsoft):** Managed cloud signing with short-lived certificates and strong out-of-the-box SmartScreen trust, though eligibility and regional availability are restricted (primarily to verified organizations/businesses in supported regions, with individual developer availability subject to Microsoft's current onboarding rules and monthly billing).

### `signtool` Integration Points (`.github/workflows/release-windows.yml` & `packaging/build_release.ps1`)
Currently, `.github/workflows/release-windows.yml` invokes `packaging/build_release.ps1 -SkipFrontend -SmokeTest`, which builds `dist\GenshinCompanion\GenshinCompanion.exe`, packages `release\GenshinCompanion-<version>-windows-portable.zip`, compiles `release\GenshinCompanion-Setup-<version>.exe` via Inno Setup 6, and writes `release\SHA256SUMS.txt` before `softprops/action-gh-release@v2` uploads the release assets.

To ensure every downloadable binary is signed and checksums remain accurate, integrate `signtool.exe` **before `SHA256SUMS.txt` generation**:

1. **Sign `dist\GenshinCompanion\GenshinCompanion.exe` first** (in `packaging/build_release.ps1`, right after the PyInstaller bundle hygiene check and **before** `portable_stage` / `Compress-Archive` and `ISCC.exe`):
   - Signing here ensures both the portable `.zip` and the installed `GenshinCompanion.exe` inside `Setup.exe` carry the Authenticode signature.
2. **Sign `release\GenshinCompanion-Setup-<version>.exe`** right after `ISCC.exe` finishes building the installer (either inside `packaging/build_release.ps1` before `SHA256SUMS.txt` generation, or in a `.github/workflows/release-windows.yml` signing step followed by regenerating `release\SHA256SUMS.txt`).
3. **Generate `release\SHA256SUMS.txt` last (after all signing steps):**
   - Authenticode signing modifies PE file contents (and signing `GenshinCompanion.exe` changes the portable `.zip` archive bytes), so `SHA256SUMS.txt` **must** be computed after `GenshinCompanion.exe`, the portable `.zip`, and `GenshinCompanion-Setup-<version>.exe` are in their final signed state.

Example `signtool` invocation (with SHA-256 file digest and RFC 3161 timestamping):
```powershell
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 `
  /d "Genshin Companion" `
  "dist\GenshinCompanion\GenshinCompanion.exe"

signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 `
  /d "Genshin Companion Setup" `
  "release\GenshinCompanion-Setup-$AppVersion.exe"
```
