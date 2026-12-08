@echo off
setlocal
title CabinGuard - Quick full check (about 25 minutes)
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Quick full check (about 25 minutes)
echo ============================================================
echo This runs: unit tests, firmware builds (if Arduino CLI is installed), the live benchmark
echo (seizures, faints, failures, attacks) and the fake "I'm OK" attack. About 25 minutes.
echo The result is written to results\ALL_CHECKS.md
echo.
%PY% run_all_checks.py --quick
if exist results\ALL_CHECKS.md start "" results\ALL_CHECKS.md
pause
