@echo off
setlocal
for %%I in ("%~dp0..\..") do set "REPO=%%~fI"
set "EXE=%REPO%\loom-desktop\src-tauri\target\release\loom-desktop.exe"

set "DO_REBUILD=0"
if /I "%~1"=="-Rebuild" set "DO_REBUILD=1"
if /I "%~1"=="--rebuild" set "DO_REBUILD=1"
if not exist "%EXE%" set "DO_REBUILD=1"

if "%DO_REBUILD%"=="1" (
    pushd "%REPO%"
    call npm --prefix loom-console run build
    if errorlevel 1 (
        popd
        exit /b %errorlevel%
    )
    popd

    for %%I in ("%USERPROFILE%\.rustup") do set "RUSTUP_HOME=%%~sI"
    for %%I in ("%USERPROFILE%\.cargo") do set "CARGO_HOME=%%~sI"
    set "CARGO_BIN=%CARGO_HOME%\bin"
    set "WINLIBS=D:\tmp\winlibs-mingw64\bin"

    pushd "%REPO%\loom-desktop\src-tauri"
    if exist "%WINLIBS%" (
        set "PATH=%WINLIBS%;%CARGO_BIN%;%SystemRoot%\System32;%SystemRoot%"
        set "CC_x86_64_pc_windows_gnu=%WINLIBS%\gcc.exe"
        set "CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=%WINLIBS%\gcc.exe"
        cargo +stable-x86_64-pc-windows-gnu build --release --features custom-protocol
    ) else (
        set "PATH=%CARGO_BIN%;%PATH%"
        cargo build --release --features custom-protocol
    )
    if errorlevel 1 (
        popd
        exit /b %errorlevel%
    )
    popd
)

if not exist "%EXE%" (
    echo ERROR: AIDE Desktop binary not found at "%EXE%"
    exit /b 1
)

start "AIDE Desktop" /D "%REPO%" "%EXE%"
echo AIDE Desktop launched -^> %EXE%
