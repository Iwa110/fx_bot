@echo off
REM register_account_snapshot.bat
REM Register FX_Account_Snapshot (hourly at :05) in Task Scheduler. Run as Administrator.
REM :05 avoids FX_Sync_History (19:50) overlap.
REM
REM WHY /ru Administrator /rl HIGHEST (not /it):
REM   /it (Interactive Only) was removed — same reason as register_sync.bat.
REM   VPS reboots (Windows Update) caused 36-day data gap (2026-10-23 to 2026-11-28).
REM   StartWhenAvailable=true (set via PowerShell below) ensures missed snapshots
REM   are written as soon as the VPS recovers from an unattended reboot.

set BAT_DIR=C:\Users\Administrator\fx_bot\vps
set VBS=%BAT_DIR%\run_hidden.vbs
set TASK_NAME=FX_Account_Snapshot
set BAT=%BAT_DIR%\account_snapshot.bat

schtasks /delete /tn "%TASK_NAME%" /f 2>nul
schtasks /create ^
  /tn "%TASK_NAME%" ^
  /tr "wscript.exe //nologo \"%VBS%\" \"%BAT%\"" ^
  /sc HOURLY ^
  /mo 1 ^
  /st 00:05 ^
  /ru Administrator ^
  /rl HIGHEST ^
  /f

if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] %TASK_NAME% registration failed. Run as Administrator.
    exit /b 1
)

REM Enable StartWhenAvailable so missed snapshots run after VPS reboot
powershell -NoProfile -Command ^
  "$t = Get-ScheduledTask -TaskName '%TASK_NAME%'; $s = $t.Settings; $s.StartWhenAvailable = $true; Set-ScheduledTask -TaskName '%TASK_NAME%' -Settings $s" 2>nul

if %ERRORLEVEL% == 0 (
    echo [OK] %TASK_NAME% registered: hourly at :05, StartWhenAvailable=true
    echo      Log: C:\Users\Administrator\fx_bot\logs\account_snapshot.log
    echo Check: schtasks /Query /TN "%TASK_NAME%" /FO LIST /V
) else (
    echo [WARN] StartWhenAvailable update failed (non-fatal). Task still registered.
)
pause
