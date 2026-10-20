@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    echo Install Python with the Windows py launcher before building.
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller==6.22.3
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --distpath dist --workpath build WatermarkStudio.spec
if errorlevel 1 goto :failed
echo Build complete: dist\WatermarkStudio\WatermarkStudio.exe
pause
exit /b
:failed
echo Build failed. Check the error above.
pause
exit /b 1
