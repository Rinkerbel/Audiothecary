@echo off
rem Starts the converter. The first time, this also downloads what it needs into the .venv folder.
setlocal
cd /d "%~dp0"
if exist ".venv\ready-2" goto run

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
%PY% -m venv .venv || goto failed
echo.
echo Step 2 of 2: downloading the parts of the app from pypi.org, about 125 MB in total:
echo   PySide6 and shiboken6   the window and the sound
echo   mutagen                 reads and writes tags
echo.
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --progress-bar on -r requirements.txt || goto failed
echo ok> ".venv\ready-2"
echo.
echo Done. Starting the app...

:run
start "" ".venv\Scripts\pythonw.exe" app.py %*
exit /b 0

:failed
echo.
echo Setting up did not work. The message above says why.
pause
exit /b 1
