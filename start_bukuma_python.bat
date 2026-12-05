@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call "%~dp0INSTALL_REQUIREMENTS.bat"
if not exist ".venv\Scripts\python.exe" exit /b 1
echo Start MySQL in XAMPP before signing in. Keep this window open.
start "" /b ".venv\Scripts\python.exe" open_when_ready.py
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
