@echo off
REM register_sync.bat
REM Register FX_Sync_History task in Task Scheduler.
REM Run as Administrator.
REM
REM Tasks registered:
REM   FX_Sync_History  19:50 JST - sync history.csv from MT5 and git push
REM     -> Claude routine on cloud analyzes at 20:00 JST and pushes to iPhone
REM
REM WHY /ru Administrator /rl HIGHEST (not /it):
REM   MT5 Python IPC requires elevated privileges.
REM   /it (Interactive Only) was removed because it prevents execution after VPS reboot
REM   when no user session exists. Windows Updates cause unattended reboots and can
REM   leave the task unexecuted for days (confirmed: 2026-10-23 to 2026-11-28, 36 days).
REM   After this change, the task can fire without an active desktop session.
REM   MT5 path_only mode (oanda_live) and credentials mode (axiory/exness) both work
REM   headlessly; if MT5 terminals are not yet running the script logs an error and exits
REM   cleanly. process_watcher.py ONLOGON trigger restarts daemons on login.
REM   StartWhenAvailable=true (set via PowerShell below) ensures missed runs execute
REM   as soon as the VPS recovers.

set BAT_DIR=C:\Users\Administrator\fx_bot\vps
set VBS=%BAT_DIR%\run_hidden.vbs

echo ==============================================
echo  FX_Sync_History Task Registration
echo ==============================================
echo.

REM ----------------------------------------------
REM FX_Sync_History - daily 19:50 JST
REM   10 min before Claude analysis routine (20:00 JST)
REM ----------------------------------------------
set TASK_NAME=FX_Sync_History
set BAT=%BAT_DIR%\sync_history_all.bat

echo [INFO] Registering: %TASK_NAME%
schtasks /delete /tn "%TASK_NAME%" /f 2>nul

schtasks /create ^
  /tn "%TASK_NAME%" ^
  /tr "wscript.exe //nologo \"%VBS%\" \"%BAT%\"" ^
  /sc DAILY ^
  /st 19:50 ^
  /ru Administrator ^
  /rl HIGHEST ^
  /f

if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] %TASK_NAME% registration failed. Run as Administrator.
    exit /b 1
)

REM Enable StartWhenAvailable so missed executions run after VPS reboot
powershell -NoProfile -Command ^
  "$t = Get-ScheduledTask -TaskName '%TASK_NAME%'; $s = $t.Settings; $s.StartWhenAvailable = $true; Set-ScheduledTask -TaskName '%TASK_NAME%' -Settings $s" 2>nul

if %ERRORLEVEL% == 0 (
    echo [OK] %TASK_NAME% registered: daily 19:50 JST, StartWhenAvailable=true
    echo      Log: C:\Users\Administrator\fx_bot\logs\sync_history.log
    echo.
    echo Check: schtasks /Query /TN "%TASK_NAME%" /FO LIST /V
) else (
    echo [WARN] StartWhenAvailable update failed (non-fatal). Task still registered.
)

REM FX_Daily_Analysis タスクは削除済み（Claude routineに移行）
schtasks /delete /tn "FX_Daily_Analysis" /f 2>nul

pause
