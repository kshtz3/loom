# Starts the Conductor host runner in the background.
# Logs: runner-logs\runner.out.log and runner-logs\runner.err.log
$ErrorActionPreference = "Stop"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$logs = Join-Path $repo "runner-logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$pidFile = Join-Path $logs "runner.pid"
if (Test-Path $pidFile) {
    $old = Get-Process -Id (Get-Content $pidFile) -ErrorAction SilentlyContinue
    if ($old) { Write-Output "Runner already running (pid $($old.Id))"; exit 0 }
}
$python = (Get-Command python -ErrorAction Stop).Source
$proc = Start-Process -FilePath $python -ArgumentList "`"$repo\scripts\automation\conductor_runner.py`"" `
    -WorkingDirectory $repo -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs "runner.out.log") -RedirectStandardError (Join-Path $logs "runner.err.log")
Set-Content $pidFile $proc.Id
Write-Output "Runner started (pid $($proc.Id))"
