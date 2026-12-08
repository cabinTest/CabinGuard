@echo off
setlocal
title CabinGuard - Live demo with the webcam as the cabin camera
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
echo  CabinGuard-ADI - Live demo with the webcam as the cabin camera
echo ============================================================
echo Same demo, but the cabin camera is YOUR webcam (face, eyes, head, pulse).
echo The video stays in memory on this PC: nothing is recorded or sent.
echo Close this window (or press Ctrl+C) to stop everything.
echo.
%PY% run_demo.py --webcam
pause
