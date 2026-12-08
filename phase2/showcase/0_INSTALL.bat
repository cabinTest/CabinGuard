@echo off
setlocal
title CabinGuard - Install (run once)
cd /d "%~dp0.."
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10 or newer was not found. Install it from https://www.python.org ^(tick "Add to PATH"^), then run 0_INSTALL.bat.
  pause
  exit /b 1
)
echo ============================================================
echo  CabinGuard-ADI - Install (run once)
echo ============================================================
echo Installing the Python packages (about 200 MB, needs internet, run once)...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Installation failed. Check your internet connection and try again.
) else (
  echo.
  echo Done. Next: double-click 1_DEMO_simulated.bat
)
pause
