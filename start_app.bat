@echo off
echo =========================================================
echo   PharmaLead AI - Full-Stack Web Application
echo   Frontend + FastAPI Backend + AI/ML Engines
echo =========================================================
set PYTHON_EXE="C:\Users\namit\AppData\Local\Programs\Python\Python314\python.exe"
cd /d "%~dp0backend"
echo Starting PharmaLead AI on http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000
if exist %PYTHON_EXE% (
    %PYTHON_EXE% -m uvicorn app.main:app --host 127.0.0.1 --port 8000
) else (
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
)
pause
