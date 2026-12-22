@echo off
cd /d "%~dp0"
echo [money] ads OFF
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ad_dns.ps1" off money
pause
