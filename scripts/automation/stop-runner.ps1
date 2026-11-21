# Stops the Conductor host runner started by start-runner.ps1.
$repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$pidFile = Join-Path $repo "runner-logs\runner.pid"
if (!(Test-Path $pidFile)) { Write-Output "Runner is not running"; exit 0 }
$proc = Get-Process -Id (Get-Content $pidFile) -ErrorAction SilentlyContinue
if ($proc) { Stop-Process -Id $proc.Id -Force; Write-Output "Runner stopped (pid $($proc.Id))" }
Remove-Item $pidFile -Force