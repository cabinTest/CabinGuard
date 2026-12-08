@echo off
setlocal
title CabinGuard - Live demo in the CARLA driving simulator
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Live demo in the CARLA driving simulator
echo ============================================================
call showcase\_start_carla.bat
if errorlevel 1 exit /b 1
echo Put CARLA on the left half of the screen and the dashboard on the right.
echo Click "Cardiac faint": the car changes to the right lane and stops; 8 other cars drive around it.
echo Close this window (or press Ctrl+C) to stop CabinGuard, then close CARLA.
echo.
%PY% run_demo.py --carla --traffic 8
pause
