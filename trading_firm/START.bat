@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
echo Installing / checking requirements...
%PY% -m pip install -q -r requirements.txt
echo Starting the 3D dashboard: http://127.0.0.1:8765
%PY% server.py
pause
