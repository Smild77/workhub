@echo off
rem WorkHub pilot on Windows: this PC is the server, phones/PCs on the same LAN open it.
rem   scripts\pilot.cmd
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "WH_LAUNCHER=1"
cd /d "%~dp0.."

echo ============================================================
echo   WorkHub - pilot mode on the LAN
echo ============================================================

call scripts\check-pc.cmd --phones
if errorlevel 1 goto failed
".venv\Scripts\python.exe" pilot\pilot_runner.py
if errorlevel 1 goto failed
exit /b 0

:failed
rem Keep the window open when it was started with a double click.
echo.
pause
exit /b 1
