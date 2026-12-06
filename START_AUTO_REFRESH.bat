@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
%PY% -m pip install feedparser requests
echo Dashboard auto-refreshes every 3 hours. Keep this window open.
%PY% science_pulse.py --serve
pause
