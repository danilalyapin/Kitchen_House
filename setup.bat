@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        echo Python launcher not found. Install Python 3.11 or newer first.
        pause
        exit /b 1
    )
    py -3 -m venv .venv
    if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed
echo.
echo Setup finished. Run start.bat to launch Kitchen House.
pause
exit /b 0
:failed
echo Setup failed. Read the error above and try again.
pause
exit /b 1
