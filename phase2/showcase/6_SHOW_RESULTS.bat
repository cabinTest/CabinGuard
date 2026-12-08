@echo off
setlocal
title CabinGuard - Open the results and the paper
cd /d "%~dp0.."
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10 or newer was not found. Install it from https://www.python.org ^(tick "Add to PATH"^), then run 0_INSTALL.bat.
  pause
  exit /b 1
)
echo ============================================================
echo  CabinGuard-ADI - Open the results and the paper
echo ============================================================
echo Opening the paper draft and the results...
if exist paper\cabinguard_phase2_paper.pdf start "" paper\cabinguard_phase2_paper.pdf
if exist docs\RESULTS_SUMMARY.md start "" docs\RESULTS_SUMMARY.md
if exist results\ALL_CHECKS.md start "" results\ALL_CHECKS.md
if exist results\benchmark_phase2.md start "" results\benchmark_phase2.md
echo Done.
timeout /t 3 >nul
