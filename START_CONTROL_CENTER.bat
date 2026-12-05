@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call "%~dp0INSTALL_REQUIREMENTS.bat"
if not exist ".venv\Scripts\python.exe" exit /b 1
".venv\Scripts\python.exe" -m bukuma_control_center --project "%~dp0."
if errorlevel 1 pause
