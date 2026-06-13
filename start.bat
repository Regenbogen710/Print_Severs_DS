@echo off
REM ============================================================
REM  Print Server — Windows Startup Script
REM ============================================================
REM  1. Ensure Python 3.10+ is installed and in PATH
REM  2. Run: pip install -r requirements.txt
REM  3. Edit config.yaml — set printer name and password
REM  4. Double-click this file or run from cmd
REM ============================================================

cd /d "%~dp0"

echo ========================================
echo   Print Server — Lenovo LJ2205
echo ========================================
echo.

REM Check if venv exists, if not create it
if not exist "venv\" (
    echo [*] Creating virtual environment...
    python -m venv venv
    echo [*] Activating venv and installing dependencies...
    call venv\Scripts\activate.bat
    pip install -r requirements.txt
) else (
    echo [*] Activating virtual environment...
    call venv\Scripts\activate.bat
)

echo [*] Starting Print Server...
echo [*] Access at: http://localhost:8080
echo [*] Press Ctrl+C to stop.
echo.

python app.py

pause
