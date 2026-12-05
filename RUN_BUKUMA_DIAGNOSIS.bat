@echo off
setlocal
cd /d "%~dp0"
title Bukuma Cacao - Error Diagnosis
call "%~dp0db_config.bat"
if exist ".venv\Scripts\python.exe" (
  set "DIAG_PY=%~dp0.venv\Scripts\python.exe"
) else (
  where py >nul 2>nul
  if not errorlevel 1 (
    set "DIAG_PY=py"
  ) else (
    set "DIAG_PY=python"
  )
)
"%DIAG_PY%" diagnose_bukuma.py > bukuma_diagnosis.txt 2>&1
if errorlevel 1 echo A diagnostic execution error occurred.
type bukuma_diagnosis.txt
echo.
echo Diagnosis saved to bukuma_diagnosis.txt
pause
