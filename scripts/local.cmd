@echo off
rem Try WorkHub on Windows WITHOUT Docker: SQLite database + demo data.
rem For trying it out only. A real server should be a Linux box with Docker
rem Engine and scripts/start.sh (HTTPS via nginx), see README.md.
rem   scripts\local.cmd
setlocal
chcp 65001 >nul
cd /d "%~dp0.."

echo [WorkHub] Checking Python ...
rem "call" matters: if python/py is a .bat shim (e.g. pyenv-win), running it
rem without call would end this script silently.
set "PY="
call py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  call python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo [WorkHub] Python not found. Install Python 3.12 or 3.13 from https://www.python.org/downloads/
  echo           and tick "Add python.exe to PATH", then run this again.
  exit /b 1
)
echo [WorkHub] Using: %PY%
call %PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
  echo [WorkHub] Python is too old. Need 3.10 or newer.
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [WorkHub] Creating .venv ...
  call %PY% -m venv .venv
  if errorlevel 1 exit /b 1
)
set "VPY=.venv\Scripts\python.exe"

echo [WorkHub] Installing packages, first time takes a minute ...
call "%VPY%" -m pip install -q --disable-pip-version-check -r requirements-local.txt
if errorlevel 1 (
  echo [WorkHub] pip install failed. On a company network pip may need a proxy:
  echo           set HTTPS_PROXY=http://PROXY-HOST:PORT   then run this again.
  exit /b 1
)

set "DJANGO_DEBUG=1"
rem Testing aid: admin can use the site as another user (user menu, "Use as..."). Never on a real server.
set "WORKHUB_ALLOW_VIEW_AS=1"
call "%VPY%" manage.py migrate -v0
if errorlevel 1 exit /b 1
call "%VPY%" manage.py seed_demo

echo.
set /p WH_VER=<VERSION
echo [WorkHub] Version %WH_VER%
echo [WorkHub] Open http://127.0.0.1:8000/   all demo accounts incl. admin: password demo1234
echo [WorkHub] Press Ctrl+C to stop.
call "%VPY%" manage.py runserver 127.0.0.1:8000
