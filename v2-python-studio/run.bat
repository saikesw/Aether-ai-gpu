@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py"
) else if exist ".venv\Scripts\python.exe" (
    start "" ".venv\Scripts\python.exe" "%~dp0main.py"
) else (
    echo AETHER: creating Python environment...
    py -3.11 -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Dependency installation failed. See README.md.
        pause
        exit /b 1
    )
    start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py"
)
endlocal
