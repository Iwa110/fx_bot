@echo off
REM spread_logger.bat
REM Record USDJPY bid/ask every second (no orders). Called by FX_Spread_Logger_0645 / _0945.

set PYTHON=C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe
set SCRIPT=C:\Users\Administrator\fx_bot\vps\spread_logger.py
set LOG=C:\Users\Administrator\fx_bot\logs\spread_logger.log
set PYTHONIOENCODING=utf-8

echo === %date% %time% === >> "%LOG%"
"%PYTHON%" "%SCRIPT%" >> "%LOG%" 2>&1
exit /b %ERRORLEVEL%
