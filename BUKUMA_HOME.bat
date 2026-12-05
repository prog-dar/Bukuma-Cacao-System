@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist "%~dp0bukuma_home.pyw" (
  echo Missing bukuma_home.pyw beside BUKUMA_HOME.bat
  pause
  exit /b 1
)
if exist "%~dp0.venv\Scripts\pythonw.exe" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0bukuma_home.pyw"
  exit /b 0
)
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw -3 "%~dp0bukuma_home.pyw"
  exit /b 0
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw "%~dp0bukuma_home.pyw"
  exit /b 0
)
echo Python is not available. Install Python or ensure your project .venv exists.
pause
exit /b 1
