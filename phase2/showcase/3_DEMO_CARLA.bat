@echo off
setlocal
title CabinGuard - Live demo in the CARLA driving simulator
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
echo  CabinGuard-ADI - Live demo in the CARLA driving simulator
echo ============================================================
rem CARLA is looked for in your home folder; set CARLA_EXE before running this file if it is somewhere else.
if not defined CARLA_EXE set "CARLA_EXE=%USERPROFILE%\CARLA_0.9.15\WindowsNoEditor\CarlaUE4.exe"
if not exist "%CARLA_EXE%" (
  echo CARLA 0.9.15 was not found at %CARLA_EXE%
  echo It is a large download ^(about 19 GB^). Set CARLA_EXE to its full path, or use 1_DEMO_simulated.bat.
  pause
  exit /b 1
)
py -3.9 -c "import carla" >nul 2>nul
if errorlevel 1 (
  echo CARLA needs Python 3.9 with the carla package:  py -3.9 -m pip install carla==0.9.15 numpy scipy
  pause
  exit /b 1
)
echo Starting CARLA (Town06 highway, about 1 minute)...
start "" "%CARLA_EXE%" -quality-level=Epic -windowed -ResX=1280 -ResY=720
%PY% showcase\wait_for_carla.py
if errorlevel 1 (
  echo CARLA did not start. Close it and try again.
  pause
  exit /b 1
)
echo Put CARLA on the left half of the screen and the dashboard on the right.
echo Click "Cardiac faint": the car changes to the right lane and stops; 8 other cars drive around it.
echo Close this window (or press Ctrl+C) to stop CabinGuard, then close CARLA.
echo.
%PY% run_demo.py --carla --traffic 8
pause
