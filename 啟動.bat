@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 請先在 BlueStacks 進入「狩獵練習場」。按 q 可以停止。
"%LOCALAPPDATA%\Programs\Python312\python.exe" hunt.py %*
pause
