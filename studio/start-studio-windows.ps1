# One-click Windows launcher for Ramen Showtime Studio on RTX 3090 Ti (PS5Killer)
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File .\studio\start-studio-windows.ps1

param(
    [int]$Port = 8765,
    [string]$BindHost = "127.0.0.1",
    [switch]$NoBrowser
)

$ErrorActionPreference = "Continue"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

Write-Host "=== Ramen Showtime Studio (Windows RTX 3090 Ti Launcher) ===" -ForegroundColor Cyan
Write-Host "Repo: $RepoRoot"

# 1. Show NVIDIA GPU status if available
$nvsmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvsmi) {
    $gpuInfo = & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>$null
    if ($gpuInfo) {
        Write-Host "GPU Detected: $gpuInfo" -ForegroundColor Green
    }
}

# 2. Auto-discover PBRT-v4 GPU binary and imgtool if not already set in env
if (-not $env:PBRT_BIN) {
    $pbrtCandidates = @(
        "C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe",
        (Join-Path $env:USERPROFILE "hero-frame\pbrt-v4\build\Release\pbrt.exe"),
        (Join-Path $RepoRoot "..\pbrt-v4\build\Release\pbrt.exe")
    )
    foreach ($cand in $pbrtCandidates) {
        if (Test-Path $cand) {
            $env:PBRT_BIN = (Resolve-Path $cand).Path
            Write-Host "Auto-detected PBRT_BIN: $env:PBRT_BIN" -ForegroundColor Green
            break
        }
    }
}
if (-not $env:IMGTOOL -and $env:PBRT_BIN) {
    $imgCand = Join-Path (Split-Path $env:PBRT_BIN -Parent) "imgtool.exe"
    if (Test-Path $imgCand) {
        $env:IMGTOOL = $imgCand
        Write-Host "Auto-detected IMGTOOL: $env:IMGTOOL" -ForegroundColor Green
    }
}

# 3. Pick Python & bootstrap .venv
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
if (-not $py) {
    Write-Host "ERROR: Python 3.10+ not found on PATH. Install Python from python.org first." -ForegroundColor Yellow
    exit 1
}

$venvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Creating virtual environment in .venv ..."
    & $py.Source -m venv (Join-Path $RepoRoot ".venv")
}

Write-Host "Ensuring Studio dependencies are installed..."
& $venvPy -m pip install --quiet --upgrade pip
& $venvPy -m pip install --quiet -r (Join-Path $RepoRoot "studio\requirements.txt")

$url = "http://${BindHost}:${Port}"
if (-not $NoBrowser) {
    Start-Process $url
}

Write-Host "Starting Ramen Showtime Studio at $url (Ctrl+C to stop)..." -ForegroundColor Cyan
& $venvPy (Join-Path $RepoRoot "studio\run.py") --host $BindHost --port $Port
