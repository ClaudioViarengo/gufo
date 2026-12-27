@echo off
setlocal
echo Gufo Suite RC14 - Windows x64 - Server or Client
echo Server mode only - the first launch checks the NPU search model and downloads missing files from Hugging Face (up to 1.53 GB).
cd /d "%~dp0"
"app\python-3.12.10-gui1\python.exe" -B -X utf8 "install.py" %*
if "%errorlevel%"=="2" (
  pause
  exit /b 2
)
if errorlevel 1 (
  echo Installation did not finish. Check the message above.
  pause
  exit /b 1
)
endlocal
