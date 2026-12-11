@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-wow-addon.ps1" %*
echo.
pause
