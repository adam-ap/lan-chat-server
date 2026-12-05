@echo off
title TERMINAL LAN CHAT v2.0
cd /d "%~dp0"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY (
  where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo.
  echo   Python 3 is needed on THIS laptop only ^(not on the other devices^).
  echo   Download it from https://www.python.org/downloads/ and tick "Add to PATH".
  echo.
  pause
  exit /b 1
)

rem Extra options pass straight through, e.g.:  start.bat --key secret123 --port 5050
%PY% server.py --open %*
echo.
pause
