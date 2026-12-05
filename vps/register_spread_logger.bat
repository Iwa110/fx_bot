@echo off
REM register_spread_logger.bat
REM Register in Task Scheduler (run as Administrator). Times are VPS local time = JST.
REM   FX_Spread_Logger_0645  MON-FRI 06:44  (records 06:45-07:30, then exits)
REM   FX_Spread_Logger_0945  MON-FRI 09:44  (records 09:45-10:40, then exits)
REM   FX_Spread_Summary      SAT 10:30      (weekly aggregation)
REM /ru Administrator /it /rl HIGHEST: MT5 Python IPC needs the same session and privileges.

set BAT_DIR=C:\Users\Administrator\fx_bot\vps
set VBS=%BAT_DIR%\run_hidden.vbs

call :register FX_Spread_Logger_0645 spread_logger.bat "MON,TUE,WED,THU,FRI" 06:44 || goto :fail
call :register FX_Spread_Logger_0945 spread_logger.bat "MON,TUE,WED,THU,FRI" 09:44 || goto :fail
call :register FX_Spread_Summary spread_summary.bat SAT 10:30 || goto :fail

echo [OK] registered. Check: schtasks /Query /TN FX_Spread_Logger_0645 /FO LIST /V
pause
exit /b 0

:register
schtasks /delete /tn "%1" /f 2>nul
schtasks /create /tn "%1" /tr "wscript.exe //nologo \"%VBS%\" \"%BAT_DIR%\%2\"" /sc WEEKLY /d %~3 /st %4 /ru Administrator /it /rl HIGHEST /f
exit /b %ERRORLEVEL%

:fail
echo [ERROR] registration failed. Run as Administrator.
pause
exit /b 1
