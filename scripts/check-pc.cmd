@echo off
rem Checks that this PC has what WorkHub needs. For anything missing it says what it
rem is, shows the command, asks, and installs it only after you type Y.
rem local.cmd and pilot.cmd run this first. To only check and install:
rem   scripts\check-pc.cmd
rem   scripts\check-pc.cmd --phones     also Windows Firewall, so phones can get in
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
rem Without this, the "py" command of newer Pythons installs Python without asking.
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
cd /d "%~dp0.."

call :find_python
if not defined PY call :install_python
if not defined PY goto failed
rem The rest is in Python: packages, port, firewall.
call %PY% scripts\check_pc.py %*
if errorlevel 1 goto failed
if defined WH_LAUNCHER exit /b 0
echo Ready. Start it with scripts\local.cmd (this PC only) or scripts\pilot.cmd (phones too).
pause
exit /b 0

:failed
if not defined WH_LAUNCHER pause
exit /b 1


:find_python
set "PY="
call :try_python py -3
call :try_python python
rem Just installed: this window does not know the new PATH yet, so look in the usual folders.
for %%V in (313 314 315 312 311) do call :try_python "%LocalAppData%\Programs\Python\Python%%V\python.exe"
for %%V in (313 314 315 312 311) do call :try_python "%ProgramFiles%\Python%%V\python.exe"
exit /b 0

:try_python
if defined PY exit /b 0
rem "call" matters: python/py can be a .bat (e.g. pyenv-win), and running that without
rem call would end this script silently.
call %* -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=%*"
exit /b 0


:install_python
echo.
echo   [MISSING]  Python 3.11 or newer. WorkHub is written in Python.
where winget >nul 2>nul
if errorlevel 1 (
  echo              This Windows has no "winget" to install it with, so do it by hand:
  echo              1. Get Python 3.13 from https://www.python.org/downloads/windows/
  echo              2. Tick "Add python.exe to PATH" in the installer.
  echo              3. Run this again.
  exit /b 1
)
echo   Command:   winget install --exact --id Python.Python.3.13 --source winget --scope user
echo              Installs Python 3.13 for your Windows account only.
echo              On a company PC, ask IT first.
echo.
set "WH_ANSWER="
set /p "WH_ANSWER=  Install it now? Type Y and press Enter (just Enter = no): "
if /i not "%WH_ANSWER%"=="Y" (
  echo   Nothing was installed. If you did type Y, switch the keyboard to English and run this again.
  exit /b 1
)
winget install --exact --id Python.Python.3.13 --source winget --scope user
call :find_python
if defined PY exit /b 0
echo.
echo   [X] Python is still not there. Read the message above, or install it from
echo       https://www.python.org/downloads/windows/ and run this again.
exit /b 1
