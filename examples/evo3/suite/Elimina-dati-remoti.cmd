@echo off
setlocal
cd /d "%~dp0"
echo Chiudi OpenCode e arresta Gufo Client con Stop-Client.cmd prima di continuare.
"python-3.12.10-gui1\python.exe" -B -X utf8 lan.py forget
pause
