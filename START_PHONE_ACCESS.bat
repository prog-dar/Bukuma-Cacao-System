@echo off
cd /d "%~dp0"
".venv\Scripts\waitress-serve.exe" --host=0.0.0.0 --port=5000 --threads=4 app:app
pause