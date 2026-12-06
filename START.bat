@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==== Science Pulse ====
set PY=python
where python >nul 2>nul || set PY=py
%PY% --version || (echo Python not found. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH". & pause & exit /b)
echo [1/2] Installing packages (first time only)...
%PY% -m pip install feedparser requests
echo [2/2] Collecting science news, please wait...
%PY% science_pulse.py
echo.
echo Finished. The dashboard is docs\index.html
pause
