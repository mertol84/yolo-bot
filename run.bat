@echo off
title ARPG YOLO Playtester Bot
cd /d "%~dp0"
echo Checking Python environment...
if not exist "venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 goto nopython
)
fc /b requirements.txt venv\installed.txt >nul 2>&1
if not errorlevel 1 goto ready
echo Installing dependencies...
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt venv\installed.txt >nul
:ready
echo.
echo Starting bot... (F8 = Pause/Resume, F9 = Kill Switch)
venv\Scripts\python.exe bot.py
goto end
:nopython
echo.
echo ERROR: Could not create the environment. Install Python 3.10+ and tick "Add Python to PATH".
goto end
:failed
echo.
echo ERROR: Installing dependencies failed. See the messages above.
:end
pause
