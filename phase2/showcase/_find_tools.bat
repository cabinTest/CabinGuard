@echo off
rem Shared helper for the other .bat files (do not run it on its own).
rem Sets PY (Python 3.10 or newer) and ARDUINO (arduino-cli, empty if not installed).
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
set "ARDUINO=%ARDUINO_CLI%"
if not defined ARDUINO for /f "delims=" %%A in ('where arduino-cli 2^>nul') do if not defined ARDUINO set "ARDUINO=%%A"
if not defined ARDUINO if exist "%USERPROFILE%\arduino-cli\arduino-cli.exe" set "ARDUINO=%USERPROFILE%\arduino-cli\arduino-cli.exe"
if defined PY exit /b 0
echo Python 3.10 or newer was not found. Install it from https://www.python.org ^(tick "Add to PATH"^), then run 0_INSTALL.bat.
pause
exit /b 1
