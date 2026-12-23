# Launches the standalone AIDE Desktop IDE (loom-desktop.exe).
# Pass -Rebuild to recompile loom-console and the native Tauri v2 release binary first.
param(
    [switch]$Rebuild
)

$ErrorActionPreference = "Stop"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$exe = Join-Path $repo "loom-desktop\src-tauri\target\release\loom-desktop.exe"

if ($Rebuild -or -not (Test-Path $exe)) {
    Push-Location $repo
    try {
        npm --prefix loom-console run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $shortProfile = (cmd /c "for %I in (`"$env:USERPROFILE`") do @echo %~sI").Trim()
        $profileRoot = if ($shortProfile) { $shortProfile } else { $env:USERPROFILE }
        $cargo = Join-Path $profileRoot ".cargo\bin"
        $env:RUSTUP_HOME = Join-Path $profileRoot ".rustup"
        $env:CARGO_HOME = Join-Path $profileRoot ".cargo"
        $winlibs = "D:\tmp\winlibs-mingw64\bin"
        $tauriDir = Join-Path $repo "loom-desktop\src-tauri"
        Push-Location $tauriDir
        if (Test-Path $winlibs) {
            $env:PATH = "$winlibs;$cargo;$env:SystemRoot\System32;$env:SystemRoot"
            $env:CC_x86_64_pc_windows_gnu = Join-Path $winlibs "gcc.exe"
            $env:CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER = Join-Path $winlibs "gcc.exe"
            cargo +stable-x86_64-pc-windows-gnu build --release --features custom-protocol
        } else {
            $env:PATH = "$cargo;$env:PATH"
            cargo build --release --features custom-protocol
        }
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
        Pop-Location
    }
}

$proc = Start-Process -FilePath $exe -WorkingDirectory $repo -PassThru
Write-Output "AIDE Desktop launched (pid $($proc.Id)) -> $exe"
