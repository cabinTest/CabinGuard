@echo off
setlocal
title CabinGuard-ADI - Start here
cd /d "%~dp0"
:menu
cls
echo ============================================================
echo  CabinGuard-ADI - what do you want to run?
echo ============================================================
echo   0  Install (run once, needs internet)
echo.
echo   1  Live demo, everything simulated          (start here)
echo   2  Live demo with your webcam
echo   3  Live demo in the CARLA driving simulator
echo   7  Live demo with the simulated wheel/seat board (Wokwi)
echo   8  Live demo with the real boards and sensors
echo  12  CARLA driving + the simulated wheel/seat board (Wokwi)
echo.
echo   4  Unit tests                                (10 seconds)
echo   5  Quick full check                          (about 25 minutes)
echo  11  Full check                                (about 1.5 hours)
echo   6  Open the paper and the results
echo.
echo   9  Build and flash the ESP32 firmware
echo  10  Build the firmware for the Wokwi simulator
echo.
echo   Q  Quit
echo.
set "N="
set /p N="Type a number and press Enter: "
if not defined N goto menu
if /i "%N%"=="q" exit /b 0
set "F="
for %%F in ("showcase\%N%_*.bat") do set "F=%%~fF"
if not defined F (
  echo There is no option %N%.
  pause
  goto menu
)
call "%F%"
goto menu
