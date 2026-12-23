@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        echo Install Python 3.11 or newer with the Python launcher first.
        goto :failed
    )
    py -3 -m venv .venv
    if errorlevel 1 goto :failed
    goto :install
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, sqlalchemy, jinja2, python_multipart, PIL" >nul 2>nul
if errorlevel 1 goto :install
goto :run

:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

:run
echo Local coursework demo. Do not expose it to the network.
".venv\Scripts\python.exe" -m app.demo
if errorlevel 1 goto :failed
exit /b 0

:failed
echo Could not start Kitchen House. Read the error above.
pause
exit /b 1
