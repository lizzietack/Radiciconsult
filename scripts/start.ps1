# Windows (PowerShell 5.1+ or PowerShell 7) equivalent of start.sh.
# Creates .env with generated secrets on first run, then builds and starts the stack.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

function New-HexSecret([int]$bytes) {
    $buf = New-Object byte[] $bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($buf); $rng.Dispose()
    -join ($buf | ForEach-Object { $_.ToString("x2") })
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

& (Join-Path $PSScriptRoot "check_ollama.ps1")
if ($LASTEXITCODE -ne 0) { Write-Warning "Ollama not reachable on the host; AI features will report unavailable." }

docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

Write-Host "Waiting for services to become healthy..."
for ($i = 0; $i -lt 60; $i++) {
    $states = docker compose ps --format "{{.Service}} {{.Health}}"
    $unhealthy = @($states | Where-Object { ($_ -split " ")[1] -ne "healthy" })
    if ($unhealthy.Count -eq 0) { break }
    Start-Sleep -Seconds 5
}
docker compose ps
$fp = if ($env:FRONTEND_PORT) { $env:FRONTEND_PORT } else { "3000" }
$bp = if ($env:BACKEND_PORT) { $env:BACKEND_PORT } else { "8000" }
Write-Host "Dashboard: http://localhost:$fp   API: http://localhost:$bp/docs"
