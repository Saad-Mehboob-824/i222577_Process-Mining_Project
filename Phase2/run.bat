@echo off
rem Phase 2: process miner web app. First run creates .venv and installs requirements.txt.
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
  echo First run: creating .venv and installing pm4py and pandas. This takes a few minutes.
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if not exist "%PY%" (
    echo Could not create .venv. Install Python 3.10 or newer from python.org and try again.
    pause
    exit /b 1
  )
  "%PY%" -m pip install --upgrade pip
  "%PY%" -m pip install -r requirements.txt || (pause & exit /b 1)
)
rem Already running? Then just open it: a second copy would fight over the port.
netstat -ano | findstr /R /C:"127.0.0.1:8520 .*LISTENING" >nul
if not errorlevel 1 (
  echo Phase 2 is already running.
  start "" http://localhost:8520
  exit /b 0
)
start "" http://localhost:8520
"%PY%" server.py 8520
