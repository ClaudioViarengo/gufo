@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-Gufo-EVO2.ps1"
set "result=%ERRORLEVEL%"
pause
exit /b %result%
