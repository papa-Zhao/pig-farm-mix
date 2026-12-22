@echo off
cd /d "%~dp0"
set MUMU_DEV=127.0.0.1:16416
echo [money 127.0.0.1:16416] hunting practice - press q to stop
"%LOCALAPPDATA%\Programs\Python312\python.exe" mumu_hunt.py %*
pause
