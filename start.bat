@echo off
rem Double-click to start Roost. The first time, it sets itself up in the .venv folder.
cd /d "%~dp0"
title Roost
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Roost needs Python 3.9 or newer. Get it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" in its first window. Then start this file again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Setting up, this takes a minute...
  %PY% -m venv .venv
)
set "RUN=.venv\Scripts\python.exe"
if not exist "%RUN%" set "RUN=%PY%"
%RUN% -c "import paramiko" >nul 2>&1 || (
  %RUN% -m pip install -q --disable-pip-version-check -r requirements.txt || echo SSH support could not be installed ^(offline?^). Roost still reads nodes over the web; it tries again next time.
)
%RUN% roost.py %*
if errorlevel 1 pause
