@echo off
setlocal
title CabinGuard - Open the results and the paper
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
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
