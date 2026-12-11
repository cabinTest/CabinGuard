@echo off
rem Shared helper for the CARLA .bat files (do not run it on its own). Needs PY (from _find_tools.bat).
rem CARLA is looked for in your home folder; set CARLA_EXE before running if it is somewhere else.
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
%PY% showcase\wait_for_carla.py --already-open
if not errorlevel 1 (
  echo CARLA is already open: using it.
  exit /b 0
)
echo Starting CARLA (Town06 highway, about 1 minute)...
start "" "%CARLA_EXE%" -quality-level=Epic -windowed -ResX=1280 -ResY=720
%PY% showcase\wait_for_carla.py
if errorlevel 1 (
  echo CARLA did not start. Close it and try again.
  pause
  exit /b 1
)
exit /b 0
