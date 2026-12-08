@echo off
setlocal
title CabinGuard - Live demo with the real boards and sensors
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Live demo with the real boards and sensors
echo ============================================================
echo Plug the boards in with USB first (flash them once with 9_FLASH_FIRMWARE.bat).
echo USB ports found on this PC:
%PY% -c "import serial.tools.list_ports as L; ports = L.comports(); print('\n'.join('   %%s  %%s' %% (p.device, p.description) for p in ports) or '   none: plug the boards in, then run this file again')"
echo.
echo Answer each question, or just press Enter to skip that part.
set "ARGS="
set "GW="
set /p GW="CAN gateway ESP32 port (for example COM6): "
if not defined GW goto radar
set "ARGS=%ARGS% --gateway %GW%"
set "ANS="
set /p ANS="Is the wheel/seat ESP32 on the CAN bus? (y/n): "
if /i "%ANS%"=="y" set "ARGS=%ARGS% --real-sensors"
set "ANS="
set /p ANS="Is the VMC ESP32 (brake/steering board) on the CAN bus? (y/n): "
if /i "%ANS%"=="y" set "ARGS=%ARGS% --no-vmc"
:radar
set "RADAR="
set /p RADAR="MR60BHA2 radar port (for example COM5): "
if defined RADAR set "ARGS=%ARGS% --radar %RADAR%"
set "ANS="
set /p ANS="Use the webcam as the cabin camera? (y/n): "
if /i "%ANS%"=="y" set "ARGS=%ARGS% --webcam"
echo.
echo Starting: run_demo.py%ARGS%
echo The dashboard opens in your browser (http://127.0.0.1:8770).
echo Close this window (or press Ctrl+C) to stop everything.
echo.
%PY% run_demo.py%ARGS%
pause
