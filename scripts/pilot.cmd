@echo off
rem WorkHub pilot on Windows: this PC is the server, phones/PCs on the same LAN open it.
rem   scripts\pilot.cmd
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0.."

echo ============================================================
echo   WorkHub - pilot mode on the LAN
echo ============================================================

echo [1/4] Checking Python ...
set "PY="
call py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  call python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo [X] Python not found. Install Python 3.12 or 3.13 from https://www.python.org/downloads/
  echo     and tick "Add python.exe to PATH", then run this again.
  exit /b 1
)
call %PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo [X] Python is too old. Need 3.10 or newer.
  exit /b 1
)

echo [2/4] Preparing .venv ...
if not exist ".venv\Scripts\python.exe" (
  call %PY% -m venv .venv
  if errorlevel 1 exit /b 1
)
set "VPY=.venv\Scripts\python.exe"

echo [3/4] Installing packages, first time takes a minute ...
call "%VPY%" -m pip install -q --disable-pip-version-check -r requirements-local.txt
if errorlevel 1 (
  echo [X] pip install failed. On a company network pip may need a proxy:
  echo     set HTTPS_PROXY=http://PROXY-HOST:PORT   then run this again.
  exit /b 1
)

echo [4/4] Starting WorkHub on the LAN ...
call "%VPY%" pilot\pilot_runner.py
