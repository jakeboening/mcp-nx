# NX MCP bridge self-test — run ON the Windows NX machine (PowerShell 5.1).
# Starts the bridge headless, pings it over TCP, asks for a stop, and reports.
# Needs an NX license (VPN to the license servers must be up).
#
#   powershell -ExecutionPolicy Bypass -File selftest.ps1

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$startCmd = Join-Path $repoRoot "nx_bridge\start_bridge.cmd"
$port = 4657
if ($env:NX_BRIDGE_PORT) { $port = [int]$env:NX_BRIDGE_PORT }
$logDir = Join-Path $env:USERPROFILE "nx_mcp"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$outLog = Join-Path $logDir "selftest-run_journal.log"

Write-Host "== NX MCP bridge self-test =="
Write-Host "Starting bridge via $startCmd (output -> $outLog)"
$proc = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"$startCmd`"" `
    -RedirectStandardOutput $outLog -RedirectStandardError "$outLog.err" `
    -NoNewWindow -PassThru

function Send-BridgeCommand($client, $writer, $reader, $cmd, $args_) {
    $req = @{ id = 1; cmd = $cmd; args = $args_ } | ConvertTo-Json -Compress
    $writer.WriteLine($req)
    $writer.Flush()
    return $reader.ReadLine()
}

# NX boot can take a while (license checkout + session init)
$deadline = (Get-Date).AddSeconds(180)
$client = $null
while ((Get-Date) -lt $deadline -and -not $client) {
    if ($proc.HasExited) { break }
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect("127.0.0.1", $port)
        $client = $c
    } catch {
        Start-Sleep -Seconds 3
    }
}

if (-not $client) {
    Write-Host "FAIL: bridge never opened port $port." -ForegroundColor Red
    Write-Host "--- last lines of run_journal output ---"
    if (Test-Path $outLog) { Get-Content $outLog -Tail 20 }
    if (Test-Path "$outLog.err") { Get-Content "$outLog.err" -Tail 20 }
    Write-Host "Common causes: no NX license (VPN down -> 'failed to initialize UFUN'),"
    Write-Host "stale UGII_BASE_DIR (re-run install.ps1), or another bridge already running."
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    exit 1
}

try {
    $stream = $client.GetStream()
    $stream.ReadTimeout = 60000
    $writer = New-Object System.IO.StreamWriter($stream)
    $reader = New-Object System.IO.StreamReader($stream)

    $pong = Send-BridgeCommand $client $writer $reader "ping" @{}
    Write-Host "ping -> $pong"

    $stopResp = Send-BridgeCommand $client $writer $reader "stop" @{}
    Write-Host "stop -> $stopResp"

    if ($pong -match '"pong":\s*true') {
        Write-Host "PASS: bridge round-trip OK." -ForegroundColor Green
        Write-Host "Paste the two lines above back to Claude to confirm."
        exit 0
    } else {
        Write-Host "FAIL: unexpected ping response." -ForegroundColor Red
        exit 1
    }
} finally {
    $client.Close()
    if (-not $proc.HasExited) {
        $proc.WaitForExit(30000) | Out-Null
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    }
}
