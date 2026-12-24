# Rebuild and restart local loom-console container (supports online Compose build, offline local-base layer, and post-deploy health checks).
param(
    [switch]$IncludeApi,
    [switch]$Offline,
    [switch]$VerifyHealth,
    [string]$ApiBaseUrl = "http://127.0.0.1:7060",
    [string]$ConsoleUrl = "http://127.0.0.1:7062"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

function Invoke-OfflineConsoleBuild {
    $ConsoleDir = Join-Path $RepoRoot "loom-console"
    Push-Location $ConsoleDir
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "loom-console npm run build failed with $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }

    $TmpDockerfile = Join-Path ([System.IO.Path]::GetTempPath()) "loom-console-offline.Dockerfile"
    $BaseImage = if (docker images -q loom-console:local) { "loom-console:local" } else { "nginx:1.27-alpine" }
    @(
        "FROM $BaseImage",
        "COPY loom-console/dist /usr/share/nginx/html",
        "COPY loom-console/docker/nginx.conf /etc/nginx/conf.d/default.conf"
    ) | Set-Content -Path $TmpDockerfile -Encoding ascii

    try {
        docker build --pull=false -t loom-console:local -f $TmpDockerfile $RepoRoot
        if ($LASTEXITCODE -ne 0) {
            throw "offline docker build for loom-console:local failed with $LASTEXITCODE"
        }
    } finally {
        Remove-Item -Path $TmpDockerfile -ErrorAction SilentlyContinue
    }
    docker compose up -d --no-deps --force-recreate loom-console
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose up loom-console failed with $LASTEXITCODE"
    }
}

Push-Location $RepoRoot
try {
    if ($IncludeApi -and -not $Offline) {
        docker compose build --pull=false loom-api loom-api-scheduler
        if ($LASTEXITCODE -ne 0) {
            throw "docker compose build loom-api failed with $LASTEXITCODE"
        }
        docker compose up -d --no-deps loom-api loom-api-scheduler
        if ($LASTEXITCODE -ne 0) {
            throw "docker compose up loom-api failed with $LASTEXITCODE"
        }
    }

    if ($Offline) {
        Invoke-OfflineConsoleBuild
        return
    }

    $buildOutput = & docker compose build --pull=false loom-console 2>&1
    if ($LASTEXITCODE -eq 0) {
        docker compose up -d --no-deps --force-recreate loom-console
        if ($LASTEXITCODE -ne 0) {
            throw "docker compose up loom-console failed with $LASTEXITCODE"
        }
    } else {
        Write-Warning "Compose build could not pull base image cleanly; falling back to -Offline host dist build..."
        $buildOutput | ForEach-Object { Write-Verbose $_ }
        Invoke-OfflineConsoleBuild
    }

    if ($VerifyHealth) {
        $apiHealth = Invoke-RestMethod -Uri "$ApiBaseUrl/health" -TimeoutSec 10
        Write-Host "API health: $($apiHealth | ConvertTo-Json -Compress)"
        $consoleResp = Invoke-WebRequest -Uri $ConsoleUrl -UseBasicParsing -TimeoutSec 10
        if ($consoleResp.StatusCode -ne 200) {
            throw "Console health check failed with status $($consoleResp.StatusCode)"
        }
        Write-Host "Console health: HTTP $($consoleResp.StatusCode) ($ConsoleUrl)"
    }
} finally {
    Pop-Location
}
