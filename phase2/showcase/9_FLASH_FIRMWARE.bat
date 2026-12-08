@echo off
setlocal
title CabinGuard - Build and flash the ESP32 firmware
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Build and flash the ESP32 firmware
echo ============================================================
if not defined ARDUINO (
  echo arduino-cli was not found. Download it from https://arduino.github.io/arduino-cli/
  echo and put arduino-cli.exe in %USERPROFILE%\arduino-cli\ ^(or set ARDUINO_CLI to its full path^).
  pause
  exit /b 1
)
echo   1  VMC (brake/steering board)          esp32:esp32:esp32
echo   2  Wheel/seat sensor node              esp32:esp32:esp32
echo   3  CAN gateway (USB to CAN bus)        esp32:esp32:esp32
echo   4  Radar bridge (XIAO ESP32-C6)        esp32:esp32:XIAO_ESP32C6
echo   0  First time only: install the ESP32 board support and the radar library
set "B="
set /p B="Which board? "
set "FQBN=esp32:esp32:esp32"
set "SKETCH="
if "%B%"=="0" goto setup
if "%B%"=="1" set "SKETCH=vmc_esp32"
if "%B%"=="2" set "SKETCH=sensor_node_esp32"
if "%B%"=="3" set "SKETCH=can_gateway_esp32"
if "%B%"=="4" set "SKETCH=radar_bridge_xiao"
if "%B%"=="4" set "FQBN=esp32:esp32:XIAO_ESP32C6"
if not defined SKETCH (
  echo Please type 0, 1, 2, 3 or 4.
  pause
  exit /b 1
)
echo USB ports found on this PC:
%PY% -c "import serial.tools.list_ports as L; ports = L.comports(); print('\n'.join('   %%s  %%s' %% (p.device, p.description) for p in ports) or '   none: plug the board in, then run this file again')"
set "PORT="
set /p PORT="Port of the board (for example COM6): "
if not defined PORT (
  echo No port given.
  pause
  exit /b 1
)
echo Writing the secret keys into the firmware (keys.h, never committed or shared)...
%PY% -m cabinguard.keys_tool
if errorlevel 1 goto fail
echo Building and flashing %SKETCH% on %PORT% (a few minutes)...
"%ARDUINO%" compile --upload -p %PORT% --fqbn %FQBN% firmware\%SKETCH%
if errorlevel 1 goto fail
echo.
echo Done: %SKETCH% is running on %PORT%.
pause
exit /b 0
:setup
echo Installing the ESP32 board support (about 300 MB, once)...
"%ARDUINO%" core update-index
"%ARDUINO%" core install esp32:esp32
"%ARDUINO%" lib install "Seeed Arduino mmWave"
echo Done. Run this file again and pick a board.
pause
exit /b 0
:fail
echo.
echo It did not work. Check the port, close any program using it, and see docs\SETUP.md.
pause
exit /b 1
