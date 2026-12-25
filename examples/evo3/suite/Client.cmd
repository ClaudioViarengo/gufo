@echo off
cd /d "%~dp0"
call Stop-Client.cmd
if errorlevel 1 exit /b 1
"python-3.12.10-gui1\python.exe" -B -X utf8 lan.py client
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "python-3.12.10-gui1\pythonw.exe" -B -X utf8 gufo-coding.py
