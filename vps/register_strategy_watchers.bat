@echo off
REM register_strategy_watchers.bat
REM Register ONLOGON watchdog tasks for grid_monitor / mr_monitor / news_monitor /
REM sma_squeeze / stat_arb_monitor / shock_monitor (none of these had any lasting Task Scheduler
REM registration - grid/mr/news/sma were only ever started by manually running
REM restart_grid.ps1 / restart_mr.ps1 / restart_news.bat / restart_sma.bat, and
REM stat_arb_monitor's own standalone ONLOGON task (FX_Stat_Arb_Monitor, added in
REM commit 3177c64) was lost from register_brokers.bat in a later rewrite. Any VPS
REM reboot or crash left them down until someone noticed and reran those scripts,
REM or in stat_arb_monitor's case, until someone noticed and re-registered it here).
REM Run as Administrator.
REM
REM Each task runs process_watcher.py <family> directly as pythonw.exe (no console,
REM no wrapping .bat that exits) - same pattern as FX_Trail_Monitor_All /
REM trail_watcher.py, so Task Scheduler's Job Object has no quick-exiting parent
REM process to clean up after. The watcher restarts any instance that crashes, and
REM also serves as the ONLOGON recovery for a VPS reboot.
REM
REM WHY /ru Administrator /it /rl HIGHEST: MT5 Python IPC requires the same
REM interactive user session AND elevated privileges as the MT5 terminals (same
REM reason as register_brokers.bat).
REM
REM NOTE: oanda_live (LIVE grid pairs) still needs a human to log the OANDA MT5
REM terminal into the account via its GUI (OTP) after every reboot - see
REM broker_config.py. The watcher will keep retrying on its own, but cannot get
REM past that OTP prompt unattended.

set PYTHONW=C:\Users\Administrator\AppData\Local\Programs\Python\Python312\pythonw.exe
set WATCHER=C:\Users\Administrator\fx_bot\vps\process_watcher.py

echo ==============================================
echo  Strategy Watchdog Task Registration
echo ==============================================
echo.

echo [INFO] Registering: FX_Grid_Monitor_All
schtasks /delete /tn "FX_Grid_Monitor_All" /f 2>nul
schtasks /create ^
  /tn "FX_Grid_Monitor_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" grid" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

echo [INFO] Registering: FX_MR_Monitor_All
schtasks /delete /tn "FX_MR_Monitor_All" /f 2>nul
schtasks /create ^
  /tn "FX_MR_Monitor_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" mr" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

echo [INFO] Registering: FX_News_Monitor_All
schtasks /delete /tn "FX_News_Monitor_All" /f 2>nul
schtasks /create ^
  /tn "FX_News_Monitor_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" news" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

echo [INFO] Registering: FX_SMA_Squeeze_All
schtasks /delete /tn "FX_SMA_Squeeze_All" /f 2>nul
schtasks /create ^
  /tn "FX_SMA_Squeeze_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" sma" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

echo [INFO] Registering: FX_Stat_Arb_Monitor_All
schtasks /delete /tn "FX_Stat_Arb_Monitor_All" /f 2>nul
schtasks /create ^
  /tn "FX_Stat_Arb_Monitor_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" stat_arb" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

echo [INFO] Registering: FX_Shock_Monitor_All
schtasks /delete /tn "FX_Shock_Monitor_All" /f 2>nul
schtasks /create ^
  /tn "FX_Shock_Monitor_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" shock" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

echo [INFO] Registering: FX_Gotobi_Monitor_All
schtasks /delete /tn "FX_Gotobi_Monitor_All" /f 2>nul
schtasks /create ^
  /tn "FX_Gotobi_Monitor_All" ^
  /tr "\"%PYTHONW%\" \"%WATCHER%\" gotobi" ^
  /sc ONLOGON ^
  /ru Administrator ^
  /it ^
  /rl HIGHEST ^
  /f

if %ERRORLEVEL% == 0 (
    echo.
    echo [OK] FX_Grid_Monitor_All / FX_MR_Monitor_All / FX_News_Monitor_All / FX_SMA_Squeeze_All / FX_Stat_Arb_Monitor_All / FX_Shock_Monitor_All / FX_Gotobi_Monitor_All registered
    echo      Logs: grid_watcher.log / mr_watcher.log / news_watcher.log / sma_watcher.log / stat_arb_watcher.log / shock_watcher.log / gotobi_watcher.log
    schtasks /query /tn "FX_Grid_Monitor_All" /fo LIST 2>nul | findstr "Task Name\|Status\|Logon"
) else (
    echo [ERROR] Registration failed. Run as Administrator.
    exit /b 1
)

pause
