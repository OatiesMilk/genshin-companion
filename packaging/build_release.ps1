param(
    [switch]$SkipFrontend,
    [switch]$InstallPyInstaller,
    [switch]$SmokeTest
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$PyInstallerExe = Join-Path $BackendDir ".venv\Scripts\pyinstaller.exe"
$SpecPath = Join-Path $PSScriptRoot "genshin_companion.spec"
$IssPath = Join-Path $PSScriptRoot "installer.iss"
$BuildDir = Join-Path $RepoRoot "build"
$DistDir = Join-Path $RepoRoot "dist"
$ReleaseDir = Join-Path $RepoRoot "release"
$BundleDir = Join-Path $DistDir "GenshinCompanion"
$ExePath = Join-Path $BundleDir "GenshinCompanion.exe"

if (-not (Test-Path $VenvPython)) {
    throw "Backend virtualenv not found at '$VenvPython'. Create it and install backend/requirements.txt first."
}

$PathsPy = Get-Content (Join-Path $BackendDir "app\paths.py") -Raw -Encoding UTF8
if ($PathsPy -match 'APP_VERSION\s*=\s*"([^"]+)"') {
    $AppVersion = $Matches[1]
} else {
    throw "Could not determine APP_VERSION from backend/app/paths.py."
}

Write-Host "Building Genshin Companion v$AppVersion..." -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "build_signin.ps1")

if (-not $SkipFrontend) {
    Push-Location $FrontendDir
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend build failed with exit code $LASTEXITCODE."
        }
    } finally {
        Pop-Location
    }
}

$FrontendIndex = Join-Path $FrontendDir "dist\index.html"
if (-not (Test-Path $FrontendIndex)) {
    throw "Built frontend not found at '$FrontendIndex'. Run 'npm run build' in frontend/ first."
}

if (-not (Test-Path $PyInstallerExe)) {
    if ($InstallPyInstaller) {
        Write-Host "Installing PyInstaller from packaging/requirements-build.txt..." -ForegroundColor Yellow
        & $VenvPython -m pip install -r (Join-Path $PSScriptRoot "requirements-build.txt")
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller installation failed with exit code $LASTEXITCODE."
        }
    } else {
        throw "PyInstaller not found in backend/.venv. Re-run with -InstallPyInstaller or run: backend\.venv\Scripts\python.exe -m pip install -r packaging\requirements-build.txt"
    }
}

Push-Location $RepoRoot
try {
    if (Test-Path $ReleaseDir) {
        Remove-Item $ReleaseDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $ReleaseDir -Force | Out-Null

    Write-Host "Running PyInstaller..." -ForegroundColor Cyan
    & $PyInstallerExe --noconfirm --clean --distpath $DistDir --workpath $BuildDir $SpecPath
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }

    if (-not (Test-Path $ExePath)) {
        throw "Expected executable not found at '$ExePath'."
    }

    # Verify zero secret/user-state files were swept into the bundle
    $Forbidden = Get-ChildItem $BundleDir -Recurse -File | Where-Object {
        $_.Name -eq ".env" -or $_.Name -eq "companion.db" -or $_.Extension -eq ".log"
    }
    if ($Forbidden) {
        $Names = ($Forbidden | ForEach-Object { $_.FullName }) -join ", "
        throw "Bundle hygiene check failed; forbidden files found in dist: $Names"
    }

    # Build Portable .zip with portable.txt marker
    $PortableStageRoot = Join-Path $BuildDir "portable_stage"
    $PortableAppDir = Join-Path $PortableStageRoot "GenshinCompanion"
    if (Test-Path $PortableStageRoot) {
        Remove-Item $PortableStageRoot -Recurse -Force
    }
    New-Item -ItemType Directory -Path $PortableStageRoot -Force | Out-Null
    Copy-Item $BundleDir $PortableAppDir -Recurse -Force
    Set-Content -Path (Join-Path $PortableAppDir "portable.txt") -Value "portable`r`n" -Encoding UTF8

    $PortableZip = Join-Path $ReleaseDir "GenshinCompanion-$AppVersion-windows-portable.zip"
    Write-Host "Creating portable zip: $PortableZip" -ForegroundColor Cyan
    Compress-Archive -Path $PortableAppDir -DestinationPath $PortableZip -Force

    # Build Inno Setup Installer if ISCC.exe is available
    $IsccCmd = Get-Command iscc -ErrorAction SilentlyContinue
    $IsccPath = $null
    if ($IsccCmd) {
        $IsccPath = $IsccCmd.Source
    } elseif (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") {
        $IsccPath = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    } elseif (Test-Path "C:\Program Files\Inno Setup 6\ISCC.exe") {
        $IsccPath = "C:\Program Files\Inno Setup 6\ISCC.exe"
    }

    if ($IsccPath) {
        Write-Host "Building Inno Setup installer via $IsccPath..." -ForegroundColor Cyan
        & $IsccPath "/DAppVersion=$AppVersion" $IssPath
        if ($LASTEXITCODE -ne 0) {
            throw "Inno Setup failed with exit code $LASTEXITCODE."
        }
    } else {
        Write-Host "Inno Setup (ISCC.exe) not installed locally; skipping Setup.exe (GitHub Actions builds it automatically)." -ForegroundColor Yellow
    }

    # Generate SHA256SUMS.txt for all release artifacts
    $Artifacts = Get-ChildItem $ReleaseDir -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | Sort-Object Name
    $HashLines = foreach ($Item in $Artifacts) {
        $Hash = (Get-FileHash -Path $Item.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$Hash  $($Item.Name)"
    }
    $SumsPath = Join-Path $ReleaseDir "SHA256SUMS.txt"
    Set-Content -Path $SumsPath -Value $HashLines -Encoding UTF8

    if ($SmokeTest) {
        Write-Host "Running packaged executable smoke test..." -ForegroundColor Cyan
        $SmokeDataDir = Join-Path $BuildDir "smoke_data"
        if (Test-Path $SmokeDataDir) {
            Remove-Item $SmokeDataDir -Recurse -Force
        }
        New-Item -ItemType Directory -Path $SmokeDataDir -Force | Out-Null

        $SmokePort = 18765
        $OldDataDir = $env:GENSHIN_COMPANION_DATA_DIR
        $OldPort = $env:GENSHIN_COMPANION_PORT
        $OldNoBrowser = $env:GENSHIN_COMPANION_NO_BROWSER
        $OldMockMode = $env:MOCK_MODE

        $env:GENSHIN_COMPANION_DATA_DIR = $SmokeDataDir
        $env:GENSHIN_COMPANION_PORT = "$SmokePort"
        $env:GENSHIN_COMPANION_NO_BROWSER = "1"
        $env:MOCK_MODE = "true"

        $Proc = $null
        try {
            $Proc = Start-Process -FilePath $ExePath -WorkingDirectory $BundleDir -PassThru
            $Healthy = $false
            $Deadline = (Get-Date).AddSeconds(35)
            while ((Get-Date) -lt $Deadline) {
                if ($Proc.HasExited) {
                    throw "Packaged executable exited prematurely with code $($Proc.ExitCode)."
                }
                try {
                    $HealthResp = Invoke-RestMethod -Uri "http://127.0.0.1:$SmokePort/api/health" -TimeoutSec 2
                    if ($HealthResp.status -eq "ok") {
                        $Healthy = $true
                        break
                    }
                } catch {
                    Start-Sleep -Milliseconds 400
                }
            }
            if (-not $Healthy) {
                throw "Timed out waiting for packaged executable health check on port $SmokePort."
            }

            $UpdateResp = Invoke-RestMethod -Uri "http://127.0.0.1:$SmokePort/api/app/update-check" -TimeoutSec 3
            if ($UpdateResp.current_version -ne $AppVersion) {
                throw "Unexpected update-check version '$($UpdateResp.current_version)' (expected '$AppVersion')."
            }

            $RootResp = Invoke-WebRequest -Uri "http://127.0.0.1:$SmokePort/" -UseBasicParsing -TimeoutSec 3
            if ($RootResp.StatusCode -ne 200 -or $RootResp.Content -notmatch '<div id="root"') {
                throw "Packaged frontend index check failed."
            }

            $SmokeDb = Join-Path $SmokeDataDir "companion.db"
            if (-not (Test-Path $SmokeDb)) {
                throw "Expected isolated DB at '$SmokeDb' was not created."
            }
            if (Test-Path (Join-Path $BundleDir "companion.db")) {
                throw "Bundle directory was polluted with companion.db."
            }
            Write-Host "Smoke test PASSED on port $SmokePort (isolated DB + frontend + API verified)." -ForegroundColor Green
        } finally {
            if ($Proc -and -not $Proc.HasExited) {
                Stop-Process -Id $Proc.Id -Force -ErrorAction SilentlyContinue
                $Proc.WaitForExit(5000) | Out-Null
            }
            $env:GENSHIN_COMPANION_DATA_DIR = $OldDataDir
            $env:GENSHIN_COMPANION_PORT = $OldPort
            $env:GENSHIN_COMPANION_NO_BROWSER = $OldNoBrowser
            $env:MOCK_MODE = $OldMockMode
        }
    }

    Write-Host "Release artifacts ready in '$ReleaseDir':" -ForegroundColor Green
    Get-ChildItem $ReleaseDir -File | Select-Object Name, @{N='MB';E={[math]::Round($_.Length/1MB, 2)}} | Format-Table -AutoSize
} finally {
    Pop-Location
}
