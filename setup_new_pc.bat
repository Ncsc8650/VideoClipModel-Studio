@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ====================================================================
echo   VideoClipModel Studio (05) - New PC One-Click Setup
echo ====================================================================

echo [1/5] Checking Python 3...
py -3 --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3 not found. Please install Python 3.11+ from python.org first.
    pause
    exit /b 1
)

echo [2/5] Creating virtual environment and installing dependencies...
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt

echo [3/5] Checking FFmpeg & FFprobe...
where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing FFmpeg via winget...
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
)

echo [4/5] Syncing .env and Antigravity Skill...
if not exist ".env" copy ".env.example" ".env" >nul
set "GLOBAL_SKILL_DIR=%USERPROFILE%\.gemini\config\skills\videoclipmodel-studio"
if not exist "%GLOBAL_SKILL_DIR%" mkdir "%GLOBAL_SKILL_DIR%"
if exist ".agents\skills\videoclipmodel-studio\SKILL.md" (
    copy /Y ".agents\skills\videoclipmodel-studio\SKILL.md" "%GLOBAL_SKILL_DIR%\SKILL.md" >nul
)

echo [5/5] Creating Desktop Shortcut...
".venv\Scripts\python.exe" create_desktop_shortcut.py

echo.
echo [DONE] Setup complete! Run start_videoclipmodel.bat to launch Studio on port 8795.
pause
