@echo off
rem Starts the newest version as if it was just installed, with empty data of its own in the folder .fresh.
rem Your usual list, edits and settings are not used and not changed.
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo First start "Start on Windows.bat" once. It downloads what the app needs.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0tools\start_newest.py" --fresh %*
if errorlevel 1 pause
