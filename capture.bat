@echo off
title ARPG Screenshot Capture
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" goto noenv
echo Saves a screenshot every 5 seconds while you play, up to 300. (F8 = Confirm window, then Pause/Resume, F9 = Stop)
venv\Scripts\python.exe capture.py --interval 5 --count 300 %*
goto end
:noenv
echo ERROR: The environment is missing. Double-click run.bat once first, then try again.
:end
pause
