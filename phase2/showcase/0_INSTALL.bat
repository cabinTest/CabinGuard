@echo off
setlocal
title CabinGuard - Install (run once)
cd /d "%~dp0.."
call showcase\_find_tools.bat
if errorlevel 1 exit /b 1
echo ============================================================
echo  CabinGuard-ADI - Install (run once)
echo ============================================================
echo Installing the Python packages (about 200 MB, needs internet, run once)...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Installation failed. Check your internet connection and try again.
) else (
  echo.
  echo Done. Next: double-click 1_DEMO_simulated.bat
)
pause
