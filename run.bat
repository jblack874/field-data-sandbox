@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is missing. Install 3.11 or later and tick "Add python.exe to PATH". & goto fail)
if not exist .venv python -m venv .venv || goto fail
.venv\Scripts\python -m pip install -q -r requirements.txt || goto fail
if not exist data\*.csv .venv\Scripts\python make_sample.py || goto fail
echo Open http://127.0.0.1:8000  (user demo, password demo, company 000)
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log
:fail
pause
