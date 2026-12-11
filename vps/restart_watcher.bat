@echo off
REM restart_watcher.bat - restart one process_watcher.py family and its daemons.
REM Usage: restart_watcher.bat mr   (or shock / gotobi / grid / news / sma / stat_arb)
REM Run AFTER `git pull origin main`, as Administrator.
chcp 65001 > nul
powershell -ExecutionPolicy Bypass -File "%~dp0restart_watcher.ps1" -Family %1
pause
