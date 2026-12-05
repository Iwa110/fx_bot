@echo off
REM spread_summary.bat
REM Weekly spread aggregation. Called by FX_Spread_Summary. Result: logs\spread_summary.md

set PYTHON=C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe
set SCRIPT=C:\Users\Administrator\fx_bot\vps\spread_summary.py
set LOG=C:\Users\Administrator\fx_bot\logs\spread_summary.log
set PYTHONIOENCODING=utf-8

echo === %date% %time% === >> "%LOG%"
"%PYTHON%" "%SCRIPT%" >> "%LOG%" 2>&1
exit /b %ERRORLEVEL%
