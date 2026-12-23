@echo off
setlocal
"%~dp0python\python.exe" -X utf8 "%~dp0prepare_models.py" %*
set "result=%ERRORLEVEL%"
pause
exit /b %result%
