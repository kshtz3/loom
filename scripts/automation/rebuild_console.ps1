# Rebuild and restart local loom-console container in background/detached mode.
param(
    [switch]$IncludeApi
)

$ErrorActionPreference = "Stop"
if ($IncludeApi) {
    docker compose up -d --build loom-api loom-console
} else {
    docker compose up -d --build loom-console
}
