@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo No existe .venv. Crea el entorno virtual primero con Python 3.11.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m gastos_bot.main

endlocal
