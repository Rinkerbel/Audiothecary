@echo off
rem Makes dist\Audiothecary.exe in the main folder, a single file that needs no Python and no downloads.
setlocal
cd /d "%~dp0.."
if not exist ".venv\ready-2" (
    echo Start the app once with "Start Audiothecary.bat" first.
    pause
    exit /b 1
)
if not exist "bin\ffmpeg.exe" (
    echo The app's own ffmpeg is missing. bin\ffmpeg.exe and bin\ffprobe.exe must be there first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-build.txt || goto failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --onefile --windowed --icon "%cd%\converter\icon.ico" ^
    --add-data "%cd%\converter\icon.ico;converter" --add-data "%cd%\bin;bin" --add-data "%cd%\LICENSE;." --add-data "%cd%\licenses;licenses" --additional-hooks-dir "%cd%\hooks" --name "Audiothecary" ^
    --workpath build --specpath build --distpath dist app.py || goto failed
echo.
echo Done: %cd%\dist\Audiothecary.exe
exit /b 0

:failed
echo.
echo Building did not work. The message above says why.
pause
exit /b 1
