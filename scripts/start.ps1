# Windows (PowerShell 5.1+ or PowerShell 7) equivalent of start.sh.
# Creates .env with generated secrets on first run, then builds and starts the stack.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1
#
# Note: "Continue" (not "Stop") on purpose. In Windows PowerShell 5.1, anything a native program such as
# docker writes to stderr becomes an error record, and "Stop" would abort the script on harmless progress
# output. Failures are detected through $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")

function New-HexSecret([int]$bytes) {
    $buf = New-Object byte[] $bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($buf); $rng.Dispose()
    -join ($buf | ForEach-Object { $_.ToString("x2") })
}

function Test-DockerRunning {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { return $false }
    docker info 2>&1 | Out-Null
    return ($LASTEXITCODE -eq 0)
}

if (-not (Test-Path ".env")) {
    $content = Get-Content ".env.example" -Raw
    $content = $content -replace "(?m)^API_KEY=.*$", ("API_KEY=" + (New-HexSecret 32))
    $content = $content -replace "(?m)^POSTGRES_PASSWORD=.*$", ("POSTGRES_PASSWORD=" + (New-HexSecret 24))
    # Write LF line endings without BOM: the file is read by Docker Compose and Linux containers.
    [System.IO.File]::WriteAllText((Join-Path (Get-Location) ".env"), ($content -replace "`r`n", "`n"),
        (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Created .env with generated API_KEY and POSTGRES_PASSWORD."
}

if (-not (Test-DockerRunning)) {
    Write-Host ""
    Write-Host "Docker is not running (or not installed)." -ForegroundColor Red
    Write-Host "Start Docker Desktop, wait until it shows 'Engine running', then run this script again."
    exit 1
}

& (Join-Path $PSScriptRoot "check_ollama.ps1")
if ($LASTEXITCODE -ne 0) { Write-Warning "Ollama check failed; AI features will report unavailable." }

Write-Host "Building and starting containers (the first run takes several minutes)..."
docker compose up --build -d
if ($LASTEXITCODE -ne 0) {
    Write-Host "docker compose up failed - see the messages above." -ForegroundColor Red
    exit 1
}

Write-Host "Waiting for services to become healthy..."
$healthy = $false
for ($i = 0; $i -lt 60; $i++) {
    $states = @(docker compose ps --format "{{.Service}} {{.Health}}" 2>$null)
    $unhealthy = @($states | Where-Object { ($_ -split " ")[1] -ne "healthy" })
    if ($states.Count -gt 0 -and $unhealthy.Count -eq 0) { $healthy = $true; break }
    Start-Sleep -Seconds 5
}
docker compose ps
if (-not $healthy) { Write-Warning "Not all services are healthy yet. Check: docker compose logs" }
$fp = if ($env:FRONTEND_PORT) { $env:FRONTEND_PORT } else { "3000" }
$bp = if ($env:BACKEND_PORT) { $env:BACKEND_PORT } else { "8000" }
Write-Host "Dashboard: http://localhost:$fp   API: http://localhost:$bp/docs"
