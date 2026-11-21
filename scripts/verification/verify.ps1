<#
.SYNOPSIS
    Runs every Conductor verification step and reports a summary.

.DESCRIPTION
    Steps: dash scan, standards check, runner unit tests, container pytest
    suite and the read-only smoke test. Every step runs even when an earlier
    one fails. Exits 0 when all steps pass and 1 otherwise.

    Works from any working directory (the repo root is resolved from
    $PSScriptRoot) and is compatible with Windows PowerShell 5.1.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verification/verify.ps1
#>
[CmdletBinding()]
param()

# Native command stderr must never abort the script; results come from $LASTEXITCODE.
$ErrorActionPreference = 'Continue'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$VerificationDir = Join-Path $RepoRoot 'scripts\verification'
$RunnerTestsDir = Join-Path $RepoRoot 'scripts\automation\tests'

function Get-PythonCommand {
    <# Returns the host Python launcher as an array: executable plus fixed args. #>
    if (Get-Command python -ErrorAction SilentlyContinue) { return @('python') }
    if (Get-Command py -ErrorAction SilentlyContinue) { return @('py', '-3') }
    return $null
}

function Invoke-Step {
    <# Runs one native command from the repo root and returns its exit code. #>
    param(
        [string]$Name,
        [string]$Exe,
        [string[]]$Arguments
    )
    Write-Host ''
    Write-Host ('=== ' + $Name + ' ===') -ForegroundColor Cyan
    if (-not (Get-Command $Exe -ErrorAction SilentlyContinue)) {
        Write-Host ('Command not found: ' + $Exe) -ForegroundColor Red
        return 127
    }
    Push-Location $RepoRoot
    try {
        # Merge stderr into stdout as plain text so PowerShell does not wrap it as errors.
        & $Exe @Arguments 2>&1 | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) {
                Write-Host ([string]$_.TargetObject)
            }
            else { Write-Host ([string]$_) }
        }
        $code = $LASTEXITCODE
    }
    catch {
        Write-Host ('Step error: ' + $_.Exception.Message) -ForegroundColor Red
        $code = 1
    }
    finally {
        Pop-Location
    }
    if ($null -eq $code) { $code = 1 }
    return [int]$code
}

[string[]]$python = Get-PythonCommand
if ($null -eq $python -or $python.Count -eq 0) {
    Write-Host 'Python was not found on PATH; host steps will fail.' -ForegroundColor Red
    $python = @('python')
}
$pyExe = $python[0]
$pyArgs = @()
if ($python.Count -gt 1) { $pyArgs = $python[1..($python.Count - 1)] }

$steps = @(
    @{ Name = 'Dash scan'; Exe = $pyExe;
       Args = $pyArgs + @((Join-Path $VerificationDir 'check_dashes.py')) },
    @{ Name = 'Standards check'; Exe = $pyExe;
       Args = $pyArgs + @((Join-Path $VerificationDir 'check_standards.py')) },
    @{ Name = 'Runner unit tests'; Exe = $pyExe;
       Args = $pyArgs + @('-m', 'unittest', 'discover', '-s', $RunnerTestsDir, '-v') },
    @{ Name = 'Container pytest suite'; Exe = 'docker';
       Args = @('exec', 'conductor-api', 'python', '-m', 'pytest', '/app/tests',
                '-p', 'no:cacheprovider', '-q') },
    @{ Name = 'Smoke test'; Exe = $pyExe;
       Args = $pyArgs + @((Join-Path $VerificationDir 'smoke_test.py')) }
)

$results = @()
foreach ($step in $steps) {
    $code = Invoke-Step -Name $step.Name -Exe $step.Exe -Arguments $step.Args
    $results += [pscustomobject]@{ Step = $step.Name; ExitCode = $code; Passed = ($code -eq 0) }
}

Write-Host ''
Write-Host '=== Summary ===' -ForegroundColor Cyan
foreach ($r in $results) {
    if ($r.Passed) {
        Write-Host ('PASS  ' + $r.Step) -ForegroundColor Green
    }
    else {
        Write-Host ('FAIL  ' + $r.Step + ' (exit ' + $r.ExitCode + ')') -ForegroundColor Red
    }
}

$failed = @($results | Where-Object { -not $_.Passed })
if ($failed.Count -gt 0) {
    Write-Host ('' + $failed.Count + ' of ' + $results.Count + ' steps failed.') -ForegroundColor Red
    exit 1
}
Write-Host ('All ' + $results.Count + ' steps passed.') -ForegroundColor Green
exit 0
