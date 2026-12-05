@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Не найден .venv. Сначала запусти run_dev.ps1 один раз.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "scripts\dev.py"
pause
