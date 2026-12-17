@echo off
rem Windows (cmd) wrapper: runs scripts/start.sh with Git Bash.
rem   scripts\start.cmd          start / update
rem   scripts\start.cmd --demo   start with demo data
setlocal
chcp 65001 >nul
cd /d "%~dp0.."

where docker >nul 2>nul
if errorlevel 1 (
  echo [WorkHub] Docker not found. Install Docker Desktop, open it, then run this again.
  exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 (
  echo [WorkHub] Docker is installed but not running. Open Docker Desktop, wait until it says "Engine running", then run this again.
  exit /b 1
)

set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%LocalAppData%\Programs\Git\bin\bash.exe"
if not exist "%GITBASH%" (
  echo [WorkHub] Git Bash not found. Install Git for Windows: https://git-scm.com/download/win
  exit /b 1
)

"%GITBASH%" scripts/start.sh %*
