@echo off
REM Arranca el Centro de practicas y abre el dashboard.
cd /d "%~dp0"
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
