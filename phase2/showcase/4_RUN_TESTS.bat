@echo off
setlocal
title CabinGuard - Unit tests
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
echo  CabinGuard-ADI - Unit tests
echo ============================================================
echo Running the unit tests (cryptography, CAN messages, attacks, privacy, sensors, safety logic)...
echo.
%PY% -m pytest -q tests
pause
