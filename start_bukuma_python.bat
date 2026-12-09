@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call "%~dp0INSTALL_REQUIREMENTS.bat"
if not exist ".venv\Scripts\python.exe" exit /b 1
".venv\Scripts\python.exe" -c "import flask, psycopg, PIL, qrcode" >nul 2>nul
if errorlevel 1 call "%~dp0INSTALL_REQUIREMENTS.bat"
if errorlevel 1 exit /b 1
echo Bukuma uses the PostgreSQL database in .env (SUPABASE_DB_URL). Keep this window open.
start "" /b ".venv\Scripts\python.exe" open_when_ready.py
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
