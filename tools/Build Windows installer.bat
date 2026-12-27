@echo off
rem Makes dist\Audiothecary-Setup.exe in the main folder, which installs the app for one user.
setlocal
cd /d "%~dp0.."
if not exist ".venv\ready-2" (
    echo Start the app once with "Start on Windows.bat" first.
    pause
    exit /b 1
)
if not exist "bin\ffmpeg.exe" (
    echo The app's own ffmpeg is missing. bin\ffmpeg.exe and bin\ffprobe.exe must be there first.
    pause
    exit /b 1
)
set "NSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
if not exist "%NSIS%" for /f "delims=" %%i in ('where makensis 2^>nul') do set "NSIS=%%i"
if not exist "%NSIS%" (
    echo NSIS was not found. In PowerShell, run:
    echo     winget install NSIS.NSIS
    echo Then start this file again.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-build.txt || goto failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --onedir --windowed --icon "%cd%\converter\icon.ico" ^
    --add-data "%cd%\converter\icon.ico;converter" --add-data "%cd%\bin;bin" --add-data "%cd%\LICENSE;." --add-data "%cd%\licenses;licenses" --additional-hooks-dir "%cd%\hooks" --name "Audiothecary" ^
    --workpath build\installer --specpath build --distpath dist app.py || goto failed
"%NSIS%" /V2 packaging\windows\installer.nsi || goto failed
echo.
echo Done: %cd%\dist\Audiothecary-Setup.exe
exit /b 0

:failed
echo.
echo Building did not work. The message above says why.
pause
exit /b 1
