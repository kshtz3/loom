# Generate mutual-TLS certificates in config/tls/ for loom-docker-proxy (CetusGuard) and loom-api.
param(
    [switch]$RestartServices
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Push-Location $RepoRoot
try {
    python (Join-Path $PSScriptRoot "generate_cetusguard_mtls.py")
    if ($LASTEXITCODE -ne 0) {
        throw "generate_cetusguard_mtls.py exited with $LASTEXITCODE"
    }
    if ($RestartServices) {
        docker compose up -d --no-deps --force-recreate loom-docker-proxy loom-api loom-api-scheduler
        if ($LASTEXITCODE -ne 0) {
            throw "docker compose recreate failed with $LASTEXITCODE"
        }
    }
} finally {
    Pop-Location
}
