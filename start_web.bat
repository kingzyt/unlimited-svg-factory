@echo off
cd /d "%~dp0"
set HF_HOME=%~dp0.cache\huggingface
set TMP=%~dp0.tmp
set TEMP=%~dp0.tmp
set PYTHONUNBUFFERED=1
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
