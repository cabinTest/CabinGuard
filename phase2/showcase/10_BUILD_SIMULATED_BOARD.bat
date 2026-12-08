@echo off
setlocal
title CabinGuard - Build the firmware for the Wokwi simulator
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Build the wheel/seat firmware for Wokwi
echo ============================================================
if not defined ARDUINO (
  echo arduino-cli was not found. See 9_FLASH_FIRMWARE.bat, option 0, and docs\SETUP.md.
  pause
  exit /b 1
)
set "ARDUINO_CLI=%ARDUINO%"
%PY% firmware\sensor_node_esp32\wokwi\build_firmware.py
if errorlevel 1 (
  echo Build failed. See firmware\sensor_node_esp32\wokwi\README.md
  pause
  exit /b 1
)
echo.
echo Next: open the folder firmware\sensor_node_esp32\wokwi in VS Code, start the Wokwi simulator,
echo then double-click 7_DEMO_SIMULATED_BOARD.bat.
where code >nul 2>nul && code firmware\sensor_node_esp32\wokwi
pause
