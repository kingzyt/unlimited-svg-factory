@echo off
setlocal
cd /d "%~dp0"

rem Optional first argument = port (default 8000).
set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"

set HF_HOME=%~dp0.cache\huggingface
set TMP=%~dp0.tmp
set TEMP=%~dp0.tmp
set PYTHONUNBUFFERED=1

if not exist ".venv\Scripts\python.exe" (
  echo [error] .venv not found. Run the setup steps from INSTALL.md first.
  pause
  exit /b 1
)

echo Unlimited-SVG local console: http://127.0.0.1:%PORT%
echo Close this window to stop the server.
echo.

rem Open the browser once the API answers (no fixed sleep).
start "" /b powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "for($i=0;$i -lt 180;$i++){try{$r=Invoke-RestMethod 'http://127.0.0.1:%PORT%/api/health' -TimeoutSec 2; if($r){Start-Process 'http://127.0.0.1:%PORT%'; break}}catch{}; Start-Sleep -Milliseconds 1000}"

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
pause
