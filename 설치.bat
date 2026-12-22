@echo off
rem Moa installer. The real work is in tools\install.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1" %*
echo.
pause
