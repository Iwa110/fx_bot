@echo off
REM restart_shock.bat - double-click launcher for the USDJPY shock momentum monitor (demo only).
REM Run AFTER `git pull origin main`.
chcp 65001 > nul
powershell -ExecutionPolicy Bypass -File "%~dp0restart_shock.ps1"
pause
