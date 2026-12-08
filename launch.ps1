$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Backend virtual environment not found at $VenvPython" -ForegroundColor Red
    exit 1
}

Write-Host "Starting Genshin Companion backend (http://127.0.0.1:8000)..." -ForegroundColor Cyan
$backendProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $BackendDir `
    -PassThru

Write-Host "Starting Genshin Companion frontend (http://localhost:5173)..." -ForegroundColor Cyan
$frontendProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--port", "5173" `
    -WorkingDirectory $FrontendDir `
    -PassThru

Write-Host "Waiting for backend warmup (RapidOCR pre-warm takes ~3-5s)..." -ForegroundColor Yellow
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
        if ($resp.status -eq "ok") {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

if ($ready) {
    Write-Host "Backend ready! Opening dashboard on http://localhost:5173 ..." -ForegroundColor Green
    Start-Process "http://localhost:5173"
} else {
    Write-Host "Backend took longer than expected to warm up; open http://localhost:5173 manually once ready." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Genshin Companion is running! Move the browser to Monitor 2 and press F11 for full-screen." -ForegroundColor Green
Write-Host "Close the two server windows (or press Ctrl+C in them) when you finish playing." -ForegroundColor DarkGray
