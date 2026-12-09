@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ====================================================================
echo   05 VideoClipModel Studio - Hybrid AI Video & FFmpeg Studio
echo ====================================================================

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Creating Python virtual environment...
    py -3 -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

if not exist ".env" (
    if exist ".env.example" copy ".env.example" ".env" >nul
)

echo [INFO] Studio UI   : http://127.0.0.1:8795
echo [INFO] Swagger Docs: http://127.0.0.1:8795/docs
echo [INFO] FlowForge   : http://127.0.0.1:8795/manifest
echo.

start "" "http://127.0.0.1:8795"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8795
pause
