@echo off
setlocal
title CabinGuard - Unit tests
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Unit tests
echo ============================================================
echo Running the unit tests (cryptography, CAN messages, attacks, privacy, sensors, safety logic)...
echo.
%PY% -m pytest -q tests
pause
