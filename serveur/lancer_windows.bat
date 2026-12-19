@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Lance d'abord installer_windows.bat
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m empreinte
pause
