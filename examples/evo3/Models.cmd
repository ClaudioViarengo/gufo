@echo off
setlocal
cd /d "%~dp0"
echo Close Gufo before changing the model library.
"python-3.12.10-gui1\python.exe" -B -X utf8 select_model.py
if errorlevel 1 (
  echo Download interrupted. Run Models.cmd again to resume.
  pause
  exit /b 1
)
echo Open Gufo Suite to use your model.
pause
