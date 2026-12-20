@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing Python environment. Please run First-Time Setup first.
  if "%VISIONSOUL_NO_PAUSE%"=="" pause
  exit /b 1
)
".venv\Scripts\python.exe" -B -X utf8 tools\start_demo_workbench.py %*
if errorlevel 1 (
  if "%VISIONSOUL_NO_PAUSE%"=="" pause
  exit /b 1
)
