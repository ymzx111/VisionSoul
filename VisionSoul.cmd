@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing Python environment. Please follow README.md first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -B -X utf8 tools\start_workbench.py %*
if errorlevel 1 (
  pause
  exit /b 1
)
