@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
%PY% -m pip install feedparser requests
%PY% science_pulse.py --schedule
echo Done: Science Pulse now updates itself every 6 hours in the background.
pause
