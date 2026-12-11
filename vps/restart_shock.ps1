# restart_shock.ps1 - Kill and restart the USDJPY shock momentum daemons (demo only)
# NOTE: this also stops the oanda_live instance and does not restart it. With the
# FX_Shock_Monitor_All watcher registered, use restart_watcher.ps1 -Family shock.
#
# Stops every running shock_monitor.py pythonw daemon, then relaunches USDJPY on the
# demo brokers (axiory + exness) as hidden background processes. Parameters come from
# shock_monitor.py (no params passed here). Live is refused inside shock_monitor.py.
#
# Usage (run on VPS after `git pull origin main`):
#   powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_shock.ps1
#
# Options:
#   -Brokers a,b   override demo brokers (default: axiory,exness)
#   -WhatIf        show what would happen without killing/starting
#
# Strategy: USDJPY shock momentum. |60-min move| / sigma(H1, 20d) >= 6 -> follow for 4h.
#   magic=20260060 / SHK_UJ / lot 0.1 / catastrophe SL 2.0x move (BT optimizer/shock_momentum_bt.py)
# Logs: shock_log_USDJPY_{broker}.txt   State: shock_monitor_state_USDJPY_{broker}.json

param(
    [string[]]$Brokers = @('axiory','exness'),
    [switch]$WhatIf
)

chcp 65001 > $null
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()

$ErrorActionPreference = 'Stop'

$pythonw = "C:\Users\Administrator\AppData\Local\Programs\Python\Python312\pythonw.exe"
$script  = "C:\Users\Administrator\fx_bot\vps\shock_monitor.py"

if (-not (Test-Path $pythonw)) { Write-Error "pythonw not found: $pythonw"; exit 1 }
if (-not (Test-Path $script))  { Write-Error "script not found: $script";  exit 1 }

# If the ONLOGON watcher (process_watcher.py shock) is running, it would relaunch the
# daemons killed below on top of the copies started here -> duplicates. Use
# restart_watcher.ps1 -Family shock instead.
$watcher = Get-CimInstance Win32_Process -Filter "name='pythonw.exe' or name='python.exe'" |
    Where-Object { $_.CommandLine -match 'process_watcher\.py"?\s+shock\s*$' }
if ($watcher) {
    Write-Host "process_watcher.py shock is running. Use instead:" -ForegroundColor Yellow
    Write-Host "  powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_watcher.ps1 -Family shock"
    exit 1
}

$pairs = @('USDJPY')

function Get-ShockProcs {
    Get-CimInstance Win32_Process -Filter "name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like '*shock_monitor.py*' }
}

# 1) Kill running shock_monitor daemons
Write-Host "=== Stopping running shock_monitor daemons ===" -ForegroundColor Cyan
$running = Get-ShockProcs
if (-not $running) {
    Write-Host "  (none running)"
} else {
    foreach ($p in $running) {
        Write-Host ("  kill PID {0}: {1}" -f $p.ProcessId, $p.CommandLine)
        if (-not $WhatIf) { Stop-Process -Id $p.ProcessId -Force }
    }
}
if (-not $WhatIf) { Start-Sleep -Seconds 2 }

# 2) Relaunch on demo brokers
Write-Host "=== Starting shock_monitor daemons (demo) ===" -ForegroundColor Cyan
foreach ($pair in $pairs) {
    foreach ($broker in $Brokers) {
        Write-Host ("  start: --pair {0} --broker {1}" -f $pair, $broker)
        if (-not $WhatIf) {
            Start-Process -FilePath $pythonw `
                          -ArgumentList $script, '--pair', $pair, '--broker', $broker `
                          -WindowStyle Hidden
            Start-Sleep -Milliseconds 500
        }
    }
}

# 3) Verify
if (-not $WhatIf) {
    Start-Sleep -Seconds 3
    Write-Host "=== Running shock_monitor daemons ===" -ForegroundColor Cyan
    $expected = $pairs.Count * $Brokers.Count
    $now = Get-ShockProcs
    $now | Select-Object ProcessId,
        @{N='args';E={ ($_.CommandLine -split 'shock_monitor.py')[1].Trim() }} |
        Format-Table -AutoSize
    Write-Host ("  {0} / {1} expected processes running" -f @($now).Count, $expected) -ForegroundColor Green
}
