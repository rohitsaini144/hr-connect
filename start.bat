@echo off
rem Double-click to start HR Connect on this computer (uses the values in the .env file).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
echo.
pause
