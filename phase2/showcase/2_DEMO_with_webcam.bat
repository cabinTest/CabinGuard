@echo off
setlocal
title CabinGuard - Live demo with the webcam as the cabin camera
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Live demo with the webcam as the cabin camera
echo ============================================================
echo Same demo, but the cabin camera is YOUR webcam (face, eyes, head, pulse).
echo The video stays in memory on this PC: nothing is recorded or sent.
echo A small window shows what the camera detects: face, eyes, head, movement, pulse.
echo To use the MediaPipe AI face model instead: py run_demo.py --webcam --mediapipe
echo Close this window (or press Ctrl+C) to stop everything.
echo.
%PY% run_demo.py --webcam
pause
