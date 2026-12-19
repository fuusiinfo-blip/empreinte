@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Installation du serveur Empreinte ===
where py >nul 2>nul
if errorlevel 1 (
  echo Python est introuvable. Installe Python 3.11 ou 3.12 depuis https://www.python.org/downloads/
  echo en cochant "Add python.exe to PATH", puis relance ce fichier.
  pause
  exit /b 1
)
py -3 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo.
echo Installation terminee. Lance maintenant lancer_windows.bat
pause
