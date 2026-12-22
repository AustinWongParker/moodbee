@echo off
rem UAT (test) copy on http://localhost:5101, from the UAT folder and its own data folder. Set PORT to change the port.
setlocal
set MOODBEE_ENV=uat
set MOODBEE_DATA_DIR=C:\Users\wongp\Projects\moodbee-uat\data
if "%PORT%"=="" set PORT=5101
call "C:\Users\wongp\Projects\moodbee-uat\scripts\run.bat"
