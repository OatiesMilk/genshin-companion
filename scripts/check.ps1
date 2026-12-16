$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend virtual environment Python not found at: $VenvPython"
    exit 1
}

function Invoke-GateStep {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )

    Write-Host "`n=== $Label ===" -ForegroundColor Cyan
    Push-Location $WorkingDirectory
    try {
        & $Action
        if ($LASTEXITCODE -ne 0) {
            throw "$Label failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

Invoke-GateStep -Label "1/6 Backend Ruff Check" -WorkingDirectory $BackendDir -Action {
    & $VenvPython -m ruff check .
}

$prevMockMode = $env:MOCK_MODE
$hadMockMode = Test-Path Env:MOCK_MODE
try {
    $env:MOCK_MODE = "true"
    Invoke-GateStep -Label "2/6 Backend Pytest (MOCK_MODE=true)" -WorkingDirectory $BackendDir -Action {
        & $VenvPython -m pytest
    }
}
finally {
    if ($hadMockMode) {
        $env:MOCK_MODE = $prevMockMode
    }
    else {
        Remove-Item Env:MOCK_MODE -ErrorAction SilentlyContinue
    }
}

Invoke-GateStep -Label "3/6 Frontend Build (tsc + Vite)" -WorkingDirectory $FrontendDir -Action {
    npm run build
}

Invoke-GateStep -Label "4/6 Frontend Lint (--max-warnings=0)" -WorkingDirectory $FrontendDir -Action {
    npm run lint
}

Invoke-GateStep -Label "5/6 Frontend Tests (Vitest)" -WorkingDirectory $FrontendDir -Action {
    npm test
}

Invoke-GateStep -Label "6/6 Git Diff Hygiene" -WorkingDirectory $RepoRoot -Action {
    git diff --check
}

Write-Host "`nAll 6 deterministic pre-review checks passed." -ForegroundColor Green
exit 0
