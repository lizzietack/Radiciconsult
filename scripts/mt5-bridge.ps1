# Starts the MT5 price bridge on this Windows PC (read-only prices from your MetaTrader 5 terminal).
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\mt5-bridge.ps1
#
# Needs: MetaTrader 5 open and logged in, and Python 3.10-3.13 (install with: winget install Python.Python.3.12).
# First run: creates bridge\.venv, installs the MetaTrader5 package, and adds MT5_BRIDGE_TOKEN to .env.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")

function New-HexSecret([int]$bytes) {
    $buf = New-Object byte[] $bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($buf); $rng.Dispose()
    -join ($buf | ForEach-Object { $_.ToString("x2") })
}

if (-not (Test-Path ".env")) {
    Write-Host ".env not found. Run scripts\start.ps1 first." -ForegroundColor Red
    exit 1
}

# The HQ and the bridge share this token, so other programs cannot use the bridge.
$envText = [System.IO.File]::ReadAllText((Join-Path (Get-Location) ".env"))
if ($envText -notmatch "(?m)^MT5_BRIDGE_TOKEN=.{24,}$") {
    $envText = $envText -replace "(?m)^MT5_BRIDGE_TOKEN=.*\r?\n?", ""
    if (-not $envText.EndsWith("`n")) { $envText += "`n" }
    $envText += "MT5_BRIDGE_TOKEN=" + (New-HexSecret 24) + "`n"
    [System.IO.File]::WriteAllText((Join-Path (Get-Location) ".env"), ($envText -replace "`r`n", "`n"),
        (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Added MT5_BRIDGE_TOKEN to .env. Restart the HQ once so it reads it:  docker compose up -d" -ForegroundColor Yellow
}

$venvPy = "bridge\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    $py = $null
    if (Get-Command py -ErrorAction SilentlyContinue) { $py = "py" }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = "python" }
    if (-not $py) {
        Write-Host "Python not found. Install it with:  winget install Python.Python.3.12  then open a new PowerShell." -ForegroundColor Red
        exit 1
    }
    Write-Host "Creating bridge\.venv ..."
    & $py -m venv bridge\.venv
    if ($LASTEXITCODE -ne 0) { Write-Host "Could not create the virtual environment." -ForegroundColor Red; exit 1 }
    & $venvPy -m pip install --quiet --upgrade pip
    & $venvPy -m pip install --quiet "MetaTrader5>=5.0.45" tzdata
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Installing MetaTrader5 failed. It needs 64-bit Python 3.10-3.13 on Windows." -ForegroundColor Red
        Remove-Item -Recurse -Force bridge\.venv
        exit 1
    }
}

# Windows Python has no time-zone database of its own; the bridge needs it for New York time.
& $venvPy -c "import tzdata" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing tzdata (time-zone data) ..."
    & $venvPy -m pip install --quiet tzdata
    if ($LASTEXITCODE -ne 0) { Write-Host "Installing tzdata failed." -ForegroundColor Red; exit 1 }
}

& $venvPy bridge\mt5_bridge.py
