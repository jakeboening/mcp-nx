# NX MCP bridge — clean install for the Windows NX machine (PowerShell 5.1).
#
# One-liner (after the repo is published; adjust the URL to its raw path):
#
#   irm https://raw.githubusercontent.com/<you>/mpc-nx/main/install/install.ps1 | iex
#
# Overrides via environment variables, set before running:
#   NX_MCP_REPO   git URL of this repo   (default below)
#   NX_MCP_HOME   install directory      (default %USERPROFILE%\nx_mcp\repo)
#   NX_MCP_NXDIR  NX installation to use (skips detection and the prompt)
#
# What it does (idempotent — safe to re-run to update):
#   1. finds the NX installation(s), lets you pick if there are several,
#      and points UGII_BASE_DIR at the chosen one (a wrong/stale value
#      breaks run_journal.exe)
#   2. clones or updates the repo
#   3. creates the bridge work directory (allow-list root) and env vars
#   4. prints how to start the bridge and run the self-test

$ErrorActionPreference = "Stop"

# Body lives in a function so failures `return` instead of `exit` —
# `exit` under `irm | iex` would close the user's PowerShell session.
function Install-NxMcpBridge {

$repoUrl = $env:NX_MCP_REPO
if (-not $repoUrl) { $repoUrl = "https://github.com/jakeboening/mpc-nx.git" }
$installDir = $env:NX_MCP_HOME
if (-not $installDir) { $installDir = Join-Path $env:USERPROFILE "nx_mcp\repo" }

Write-Host "== NX MCP bridge install =="

# -- 1. locate NX (prompt if several) and set UGII_BASE_DIR ------------------
function Test-NxDir($dir) {
    return (Test-Path (Join-Path $dir "NXBIN\run_journal.exe"))
}

$nxDir = $env:NX_MCP_NXDIR
if ($nxDir -and -not (Test-NxDir $nxDir)) {
    Write-Host "ERROR: NX_MCP_NXDIR='$nxDir' has no NXBIN\run_journal.exe." -ForegroundColor Red
    return
}
if (-not $nxDir) {
    $candidates = @()
    foreach ($root in @("C:\Programs\Siemens", "C:\Program Files\Siemens")) {
        if (Test-Path $root) {
            $candidates += Get-ChildItem $root -Directory |
                Where-Object { Test-NxDir $_.FullName } |
                ForEach-Object { $_.FullName }
        }
    }
    $candidates = @($candidates | Sort-Object -Unique)
    if ($candidates.Count -eq 0) {
        Write-Host "ERROR: no NX installation with NXBIN\run_journal.exe found under" -ForegroundColor Red
        Write-Host "       C:\Programs\Siemens or C:\Program Files\Siemens." -ForegroundColor Red
        Write-Host "       Set NX_MCP_NXDIR to your NX directory and re-run."
        return
    } elseif ($candidates.Count -eq 1) {
        $nxDir = $candidates[0]
    } else {
        # default: newest directory whose name starts with NX, else first —
        # empty input (Enter, or a non-interactive shell) takes the default
        $default = @($candidates | Where-Object { (Split-Path $_ -Leaf) -like "NX*" } |
            Sort-Object { Split-Path $_ -Leaf } -Descending | Select-Object -First 1)
        if ($default.Count -eq 0) { $default = @($candidates[0]) }
        $defaultIndex = [Array]::IndexOf($candidates, $default[0]) + 1

        Write-Host "Multiple NX installations found:"
        for ($i = 0; $i -lt $candidates.Count; $i++) {
            Write-Host ("  [{0}] {1}" -f ($i + 1), $candidates[$i])
        }
        $nxDir = $null
        for ($attempt = 0; $attempt -lt 5 -and -not $nxDir; $attempt++) {
            $choice = Read-Host ("Which NX should the bridge use? [1-{0}, Enter = {1}]" `
                -f $candidates.Count, $defaultIndex)
            if ([string]::IsNullOrWhiteSpace($choice)) {
                $nxDir = $default[0]
            } elseif ($choice -match '^\d+$' -and [int]$choice -ge 1 -and
                      [int]$choice -le $candidates.Count) {
                $nxDir = $candidates[[int]$choice - 1]
            } else {
                Write-Host "  '$choice' is not a valid choice."
            }
        }
        if (-not $nxDir) {
            Write-Host "ERROR: no valid selection. Set NX_MCP_NXDIR to your NX directory and re-run." -ForegroundColor Red
            return
        }
    }
}
Write-Host "Using NX at: $nxDir"
if ($env:UGII_BASE_DIR -ne $nxDir) {
    Write-Host "Repairing UGII_BASE_DIR (was: '$($env:UGII_BASE_DIR)')"
    setx UGII_BASE_DIR $nxDir | Out-Null
    $env:UGII_BASE_DIR = $nxDir
}

# -- 2. clone or update the repo --------------------------------------------
if (Test-Path (Join-Path $installDir ".git")) {
    Write-Host "Updating existing repo in $installDir"
    git -C $installDir pull --ff-only
} else {
    Write-Host "Cloning $repoUrl -> $installDir"
    New-Item -ItemType Directory -Force -Path (Split-Path $installDir) | Out-Null
    git clone $repoUrl $installDir
}

# -- 3. work directory + bridge configuration -------------------------------
$workDir = Join-Path $env:USERPROFILE "nxwork"
if (-not (Test-Path $workDir)) { New-Item -ItemType Directory -Path $workDir | Out-Null }
if (-not $env:NX_BRIDGE_ALLOWED_DIRS) {
    setx NX_BRIDGE_ALLOWED_DIRS $workDir | Out-Null
    $env:NX_BRIDGE_ALLOWED_DIRS = $workDir
}
if (-not $env:NX_BRIDGE_PORT) {
    setx NX_BRIDGE_PORT "4657" | Out-Null
    $env:NX_BRIDGE_PORT = "4657"
}

# -- 4. next steps -----------------------------------------------------------
Write-Host ""
Write-Host "Installed. Next steps:" -ForegroundColor Green
Write-Host "  self-test (needs NX license / VPN):"
Write-Host "    powershell -ExecutionPolicy Bypass -File `"$installDir\install\selftest.ps1`""
Write-Host "  start the bridge headless (blocks until 'stop' command):"
Write-Host "    `"$installDir\nx_bridge\start_bridge.cmd`""
Write-Host "  or in the NX GUI: Tools > Journal > Play $installDir\nx_bridge\bridge.py"
Write-Host "     (the NX UI is blocked while the bridge serves; stop via the nx_stop_bridge tool)"
Write-Host "  part files the bridge may touch live under: $workDir"

}

Install-NxMcpBridge
