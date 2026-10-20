@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    set "WM_PY=py -3"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python 3.10 or later was not found. Please install Python first.
        pause
        exit /b 1
    )
    set "WM_PY=python"
)
for /f "delims=" %%P in ('%WM_PY% -c "import sys; print(sys.executable)"') do set "WM_SYSTEMPY=%%P"
if defined WM_SYSTEMPY (
    "%WM_SYSTEMPY%" -c "import PySide6, pymupdf, PIL, win32com.client" >nul 2>nul
    if not errorlevel 1 (
        for %%P in ("%WM_SYSTEMPY%") do (
            if exist "%%~dpPpythonw.exe" (
                start "" "%%~dpPpythonw.exe" "%~dp0watermark_gui.py" %*
                exit /b
            )
        )
    )
)
if not exist ".venv\Scripts\python.exe" (
    %WM_PY% -m venv .venv
    if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -c "import PySide6, pymupdf, PIL, win32com.client" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies for the first launch. Internet is required for installation.
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :failed
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0watermark_gui.py" %*
exit /b
:failed
echo Setup failed. Check the error above and try again.
pause
exit /b 1
