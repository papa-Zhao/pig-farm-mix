@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 自動清便便:每 60 秒檢查一次。按 q 可以停止。
"%LOCALAPPDATA%\Programs\Python312\python.exe" clean.py %*
pause
