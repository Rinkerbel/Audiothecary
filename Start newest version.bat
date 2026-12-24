@echo off
rem Gets the newest version from GitHub and starts it, without a build. The code goes into the folder .newest.
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo First start "Start on Windows.bat" once. It downloads what the app needs.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0tools\start_newest.py" %*
if errorlevel 1 pause
