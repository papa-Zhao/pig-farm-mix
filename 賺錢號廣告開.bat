@echo off
cd /d "%~dp0"
echo [money] ads ON  (remember to run the OFF file after the video)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ad_dns.ps1" on money
pause
