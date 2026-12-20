@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   VisionSoul First-Time Setup (Windows)
echo ==================================================

set "PY_CMD="
py -3.13 -c "import sys; sys.exit(sys.version_info[:2]!=(3,13) or sys.maxsize<2**32)" >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3.13"
if not defined PY_CMD (
  python -c "import sys; sys.exit(sys.version_info[:2]!=(3,13) or sys.maxsize<2**32)" >nul 2>nul
  if not errorlevel 1 set "PY_CMD=python"
)

if not defined PY_CMD (
  echo [ERROR] 64-bit Python 3.13 was not found.
  echo Download: https://www.python.org/downloads/windows/
  echo Please check "Add python.exe to PATH" and "tcl/tk and IDLE" during setup.
  if "%VISIONSOUL_NO_PAUSE%"=="" pause
  exit /b 1
)

%PY_CMD% -B -X utf8 tools\setup_visionsoul.py %*
if errorlevel 1 (
  echo.
  echo [FAILED] Setup did not finish. Please check the messages above and retry.
  if "%VISIONSOUL_NO_PAUSE%"=="" pause
  exit /b 1
)

if "%VISIONSOUL_NO_PAUSE%"=="" pause
exit /b 0
