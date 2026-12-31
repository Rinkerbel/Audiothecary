@echo off
rem Opens a menu to start any version of Audiothecary from the code, with real, dev or temp data.
rem The first time, it also downloads what the app needs into the .venv folder.
setlocal
title Start Audiothecary
set "HERE=%~dp0"
if exist "%HERE%.venv\ready-2" goto run

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY (
    echo Python 3.10 or newer was not found. In PowerShell, run:
    echo     winget install Python.Python.3.13
    echo Then start this file again.
    pause
    exit /b 1
)
echo Setting up for the first time. This is only needed once.
echo.
echo Step 1 of 2: making the .venv folder next to this file. Nothing is downloaded yet.
if not exist "%HERE%.venv\Scripts\python.exe" %PY% -m venv "%HERE%.venv" || goto failed
echo.
echo Step 2 of 2: downloading the parts of the app from pypi.org, about 125 MB in total:
echo   PySide6 and shiboken6   the window and the sound
echo   mutagen                 reads and writes tags
echo.
"%HERE%.venv\Scripts\python.exe" -m pip install --disable-pip-version-check --progress-bar on -r "%HERE%requirements.txt"
if errorlevel 1 goto failed
echo ok> "%HERE%.venv\ready-2"

:run
"%HERE%.venv\Scripts\python.exe" "%HERE%tools\start_menu.py" %*
if errorlevel 1 pause
exit /b

:failed
echo.
echo Setting up did not work. The message above says why.
pause
exit /b 1
