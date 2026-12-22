@echo off
rem Local copy of production (main branch) on http://localhost:5100. Set PORT to change the port.
rem Runs in dev mode (plain http, banner "Local"): real production mode needs HTTPS.
setlocal
set MOODBEE_ENV=dev
if "%PORT%"=="" set PORT=5100
call "%~dp0scripts\run.bat"
