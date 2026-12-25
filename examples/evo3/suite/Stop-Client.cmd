@echo off
cd /d "%~dp0"
"python-3.12.10-gui1\python.exe" -B -X utf8 lan.py stop
if errorlevel 1 (
  pause
  exit /b 1
)
