@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Installing / checking requirements...
python -m pip install -q -r requirements.txt
echo Starting the 3D dashboard: http://127.0.0.1:8765
python server.py
pause
