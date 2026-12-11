@echo off
setlocal
title CabinGuard - CARLA with the simulated wheel and seat board (Wokwi)
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - CARLA driving + the simulated wheel/seat board
echo ============================================================
echo The car drives in CARLA. The driver's hands and seat come from our real ESP32 firmware
echo running in the Wokwi simulator, and the board chimes and vibrates with CabinGuard's state.
echo.
echo BEFORE this:
echo   1. 10_BUILD_SIMULATED_BOARD.bat (once), then start the Wokwi simulator in VS Code.
echo   2. Keep both hand switches ON while driving normally.
echo Keep the VS Code window with the Wokwi board visible: Wokwi pauses the board when VS Code is hidden.
echo.
pause
call showcase\_start_carla.bat
if errorlevel 1 exit /b 1
echo.
echo Put CARLA on the left, the dashboard on the right and the Wokwi board in a corner.
echo To show a faint: click "Cardiac faint" and flip BOTH hand switches OFF in Wokwi.
echo The board chimes, the car slows down, changes to the right lane and stops; then the call goes out.
echo The "I'm OK" button on the board is signed. It cancels the alert only if the other sensors agree
echo the driver is fine; during a faint it only delays the stop, so the car still stops.
echo Close this window (or press Ctrl+C) to stop CabinGuard, then close CARLA.
echo.
%PY% run_demo.py --carla --traffic 8 --gateway rfc2217://localhost:4000 --real-sensors
pause
