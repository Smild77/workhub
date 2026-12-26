@echo off
rem Try WorkHub on Windows WITHOUT Docker: SQLite database + demo data.
rem Only this PC can open it. For phones and other PCs use scripts\pilot.cmd.
rem For trying it out only. A real server should be a Linux box with Docker
rem Engine and scripts/start.sh (HTTPS via nginx), see README.md.
rem   scripts\local.cmd
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "WH_LAUNCHER=1"
cd /d "%~dp0.."

call scripts\check-pc.cmd
if errorlevel 1 goto failed

set "VPY=.venv\Scripts\python.exe"
set "DJANGO_DEBUG=1"
rem Testing aid: admin can use the site as another user (user menu, "Use as..."). Never on a real server.
set "WORKHUB_ALLOW_VIEW_AS=1"
"%VPY%" manage.py migrate -v0
if errorlevel 1 goto failed
"%VPY%" manage.py seed_demo
if errorlevel 1 goto failed

echo.
set /p WH_VER=<VERSION
echo [WorkHub] Version %WH_VER%
echo [WorkHub] Open http://127.0.0.1:8000/
"%VPY%" manage.py demo_login
echo [WorkHub] Press Ctrl+C to stop.
"%VPY%" manage.py runserver 127.0.0.1:8000
if errorlevel 1 goto failed
exit /b 0

:failed
rem Keep the window open when it was started with a double click.
echo.
pause
exit /b 1
