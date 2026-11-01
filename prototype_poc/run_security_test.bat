@echo off
setlocal
cd /d "%~dp0"
title CabinGuard-ADI security test
set "CHECK=import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
set "PY="

py -3 -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto run

python -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto run

echo.
echo Python 3.9 or newer was not found.
echo Install it from https://www.python.org/downloads/
echo During setup, tick "Add Python to PATH", then run this file again.
echo.
pause
exit /b 1

:run
%PY% secoc_engine.py
set "CODE=%ERRORLEVEL%"
echo.
if not "%CODE%"=="0" echo It stopped with an error. See the messages above.
pause
exit /b %CODE%
