@echo off
rem Starts the converter. The first time, this also downloads what it needs into the .venv folder.
setlocal
cd /d "%~dp0"
if exist ".venv\ready" goto run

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
echo Setting up for the first time. This can take a few minutes...
%PY% -m venv .venv || goto failed
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto failed
echo ok> ".venv\ready"

:run
start "" ".venv\Scripts\pythonw.exe" app.py %*
exit /b 0

:failed
echo.
echo Setting up did not work. The message above says why.
pause
exit /b 1
