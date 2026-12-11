@echo off
setlocal
title CabinGuard - Demo with the simulated wheel and seat board (Wokwi)
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Demo with the simulated wheel and seat board
echo ============================================================
echo Our real ESP32 firmware runs in the Wokwi simulator in VS Code and is connected to CabinGuard.
echo BEFORE this: start the simulator (firmware\sensor_node_esp32\wokwi\README.md, steps 1-3).
echo Then flip the hand switches, move the seat sliders and press "I'm OK" in the simulator.
echo Keep the VS Code window with the Wokwi board visible: Wokwi pauses the board when VS Code is hidden.
echo Close this window (or press Ctrl+C) to stop everything.
echo.
%PY% run_demo.py --gateway rfc2217://localhost:4000 --real-sensors
pause
