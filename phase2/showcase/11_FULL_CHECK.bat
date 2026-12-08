@echo off
setlocal
title CabinGuard - Full check (about 1.5 hours)
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Full check (about 1.5 hours)
echo ============================================================
echo Everything in 5_QUICK_CHECK.bat, plus the extended benchmark (20 drivers), the CARLA runs,
echo the real-data evaluations and the paper build. The result is written to results\ALL_CHECKS.md
echo.
set "ARGS="
set "ANS="
set /p ANS="Include the CARLA runs? Needs CARLA installed and a strong PC. (y/n): "
if /i not "%ANS%"=="y" set "ARGS=--no-carla"
%PY% run_all_checks.py %ARGS%
if exist results\ALL_CHECKS.md start "" results\ALL_CHECKS.md
pause
