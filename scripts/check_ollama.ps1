# Verify native Ollama from the host and from inside the Docker network (Windows).
# "Continue" so docker's stderr output cannot abort the script under Windows PowerShell 5.1.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "..")
$url = if ($env:OLLAMA_HOST_URL) { $env:OLLAMA_HOST_URL } else { "http://localhost:11434" }
try {
    $v = Invoke-RestMethod -Uri "$url/api/version" -TimeoutSec 5
    Write-Host "Host: Ollama reachable at $url (version $($v.version))"
    $tags = Invoke-RestMethod -Uri "$url/api/tags" -TimeoutSec 5
    foreach ($m in $tags.models) { Write-Host "  model: $($m.name)" }
} catch {
    Write-Host "Host: Ollama NOT reachable at $url. Start the Ollama app or run: ollama serve"
    exit 1
}

# The container-side check only applies once the stack is running.
docker info 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  (Docker not running: skipped the check from inside containers)"
    exit 0
}
$backend = docker compose ps backend -q 2>$null
if ($backend) {
    docker compose exec -T backend python -m app.healthprobe http://host.docker.internal:11434/api/version
    if ($LASTEXITCODE -eq 0) { Write-Host "  <- reachable from containers via host.docker.internal" }
    else { Write-Host "Containers cannot reach host.docker.internal:11434 (check Windows Firewall)"; exit 1 }
}
exit 0
