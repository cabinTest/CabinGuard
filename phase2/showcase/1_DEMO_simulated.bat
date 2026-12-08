@echo off
setlocal
title CabinGuard - Live demo (everything simulated)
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
echo  CabinGuard-ADI - Live demo (everything simulated)
echo ============================================================
echo The dashboard opens in your browser (http://127.0.0.1:8770).
echo Click a scenario on the left: "Cardiac faint" or "Epileptic seizure". The event starts 10 s later.
echo Watch: Alert - Verification - Controlled deceleration - Safe positioning - Safe stop - Emergency call.
echo Then try the Failures and Attacks buttons.
echo Close this window (or press Ctrl+C) to stop everything.
echo.
%PY% run_demo.py
pause
