@echo off
setlocal
cd /d "%~dp0"
title Bukuma Cacao - Safe Column Repair
if not exist "%~dp0db_config.bat" (
  echo ERROR: Missing db_config.bat
  pause
  exit /b 1
)
call "%~dp0db_config.bat"

if exist ".venv\Scripts\python.exe" (
  set "PY_EXE=%~dp0.venv\Scripts\python.exe"
) else (
  where py >nul 2>nul
  if not errorlevel 1 (
    set "PY_EXE=py"
  ) else (
    set "PY_EXE=python"
  )
)
echo.
echo Checking which Bukuma Cacao columns are missing...
"%PY_EXE%" repair_bukuma_columns.py
if errorlevel 1 goto failed

echo.
echo IMPORTANT: Export a backup of your database in phpMyAdmin first.
choice /c YN /m "Have you exported a backup and want to ADD the missing columns"
if errorlevel 2 goto cancelled
"%PY_EXE%" repair_bukuma_columns.py --apply
if errorlevel 1 goto failed

echo.
echo Column repair completed. Restart the app and rerun your diagnosis.
goto done
:failed
echo.
echo Repair failed or could not check MySQL. Review the error above.
goto done
:cancelled
echo.
echo Cancelled without making database changes.
:done
pause
