# restart_watcher.ps1 - Restart one process_watcher.py family and its daemons
#
# Use this (instead of restart_mr.ps1 / restart_shock.ps1) once the family's
# ONLOGON watcher task is registered (register_strategy_watchers.bat). Those
# scripts kill the daemons and start their own copies; a running watcher then
# relaunches the killed ones as well, which leaves two daemons per pair.
#
# Steps:
#   1) stop the running process_watcher.py <family> process(es)
#   2) stop every daemon of that family (all brokers, live included)
#   3) schtasks /run the family's task -> a fresh watcher reads the current
#      instance list from process_watcher.py and starts every instance
#
# Usage (run on VPS after `git pull origin main`, as Administrator):
#   powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_watcher.ps1 -Family mr
#   powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_watcher.ps1 -Family shock
#
# Options:
#   -WhatIf   show what would happen without killing/starting
#
# NOTE: the mr family includes AUDCAD on oanda_live. It is stopped here and
# relaunched by the watcher; the OANDA MT5 terminal must already be logged in.

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('grid','mr','news','sma','stat_arb','shock','gotobi')]
    [string]$Family,
    [switch]$WhatIf
)

chcp 65001 > $null
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$ErrorActionPreference = 'Stop'

$map = @{
    'grid'     = @{ task = 'FX_Grid_Monitor_All';     script = 'grid_monitor.py' }
    'mr'       = @{ task = 'FX_MR_Monitor_All';       script = 'mr_monitor.py' }
    'news'     = @{ task = 'FX_News_Monitor_All';     script = 'news_monitor.py' }
    'sma'      = @{ task = 'FX_SMA_Squeeze_All';      script = 'sma_squeeze.py' }
    'stat_arb' = @{ task = 'FX_Stat_Arb_Monitor_All'; script = 'stat_arb_monitor.py' }
    'shock'    = @{ task = 'FX_Shock_Monitor_All';    script = 'shock_monitor.py' }
    'gotobi'   = @{ task = 'FX_Gotobi_Monitor_All';   script = 'gotobi_monitor.py' }
}
$task   = $map[$Family].task
$daemon = $map[$Family].script

# The task must exist, or nothing would come back after step 2.
schtasks /query /tn $task > $null 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Error "task $task not registered. Run register_strategy_watchers.bat as Administrator first."
    exit 1
}

function Get-PyProcs {
    Get-CimInstance Win32_Process -Filter "name='pythonw.exe' or name='python.exe'"
}

# 1) Stop the watcher for this family
$re = 'process_watcher\.py"?\s+' + [regex]::Escape($Family) + '\s*$'
$watchers = Get-PyProcs | Where-Object { $_.CommandLine -match $re }
Write-Host "=== Stopping process_watcher.py $Family ===" -ForegroundColor Cyan
if (-not $watchers) { Write-Host "  (none running)" }
foreach ($p in $watchers) {
    Write-Host ("  kill PID {0}: {1}" -f $p.ProcessId, $p.CommandLine)
    if (-not $WhatIf) { Stop-Process -Id $p.ProcessId -Force }
}
if (-not $WhatIf) { schtasks /end /tn $task > $null 2>&1; Start-Sleep -Seconds 1 }

# 2) Stop the family's daemons
$daemons = Get-PyProcs | Where-Object { $_.CommandLine -like ('*' + $daemon + '*') }
Write-Host "=== Stopping $daemon daemons ===" -ForegroundColor Cyan
if (-not $daemons) { Write-Host "  (none running)" }
foreach ($p in $daemons) {
    Write-Host ("  kill PID {0}: {1}" -f $p.ProcessId, $p.CommandLine)
    if (-not $WhatIf) { Stop-Process -Id $p.ProcessId -Force }
}
if (-not $WhatIf) { Start-Sleep -Seconds 2 }   # let MT5/handles release

# 3) Start a fresh watcher via the task
Write-Host "=== schtasks /run $task ===" -ForegroundColor Cyan
if ($WhatIf) { exit 0 }
schtasks /run /tn $task
Start-Sleep -Seconds 15
Write-Host "=== Running $daemon daemons ===" -ForegroundColor Cyan
$now = Get-PyProcs | Where-Object { $_.CommandLine -like ('*' + $daemon + '*') }
foreach ($p in $now) { Write-Host ("  PID {0}: {1}" -f $p.ProcessId, $p.CommandLine) }
Write-Host ("  {0} running. Watcher log: vps\{1}_watcher.log" -f @($now).Count, $Family)
