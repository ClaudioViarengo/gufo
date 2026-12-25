@echo off
setlocal
cd /d "%~dp0"
"python-3.12.10-gui1\python.exe" -B -X utf8 context_sync.py
if errorlevel 1 (
  echo Controlla che il server sia raggiungibile e che il client sia abbinato.
  pause
  exit /b 1
)
echo Verifica completata. Rapporto in Verifica-contesto.txt
pause
