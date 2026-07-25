@echo off
rem Start the NX MCP bridge in a headless NX session (run_journal.exe).
rem Blocks until the bridge receives a "stop" command. Output goes to the
rem console and %USERPROFILE%\nx_mcp\bridge.log.
setlocal enabledelayedexpansion

rem -- locate NX: honor UGII_BASE_DIR if valid, else scan known install roots
if exist "%UGII_BASE_DIR%\NXBIN\run_journal.exe" goto :found
for /d %%d in ("C:\Programs\Siemens\NX*" "C:\Program Files\Siemens\NX*") do (
    if exist "%%~d\NXBIN\run_journal.exe" set "UGII_BASE_DIR=%%~d"
)
if not exist "%UGII_BASE_DIR%\NXBIN\run_journal.exe" (
    echo ERROR: could not find run_journal.exe under C:\Programs\Siemens\NX* ^
or C:\Program Files\Siemens\NX*. Set UGII_BASE_DIR and retry.
    exit /b 1
)
:found
echo Using NX at %UGII_BASE_DIR%

if "%NX_BRIDGE_PORT%"=="" set "NX_BRIDGE_PORT=4657"
if "%NX_BRIDGE_ALLOWED_DIRS%"=="" set "NX_BRIDGE_ALLOWED_DIRS=%USERPROFILE%\nxwork"
if not exist "%NX_BRIDGE_ALLOWED_DIRS%" mkdir "%NX_BRIDGE_ALLOWED_DIRS%" 2>nul

echo Starting NX bridge on port %NX_BRIDGE_PORT% (allowed: %NX_BRIDGE_ALLOWED_DIRS%)
"%UGII_BASE_DIR%\NXBIN\run_journal.exe" "%~dp0bridge.py"
