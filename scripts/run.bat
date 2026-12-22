@echo off
rem Shared by start.bat, uat.bat and the preview (.claude/launch.json).
rem Creates .venv and installs requirements when needed, updates the database, then runs moodbee on PORT.
setlocal
cd /d "%~dp0.."
if "%MOODBEE_ENV%"=="" set MOODBEE_ENV=dev
if "%PORT%"=="" set PORT=5100

if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv ...
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
  if not exist ".venv\Scripts\python.exe" (
    echo Could not create .venv. Install Python 3.12 from https://www.python.org/downloads/ and try again.
    exit /b 1
  )
)

rem Install requirements on first run, and again whenever requirements.txt changes.
fc /b requirements.txt ".venv\installed-requirements.txt" >nul 2>nul
if errorlevel 1 (
  echo Installing requirements ...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || exit /b 1
  copy /y requirements.txt ".venv\installed-requirements.txt" >nul
)

".venv\Scripts\python.exe" wsgi.py
