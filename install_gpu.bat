@echo off
title Install NVIDIA GPU support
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
echo Installing the CUDA build of PyTorch (a download of several GB)...
venv\Scripts\python.exe -m pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu126
if errorlevel 1 goto failed
venv\Scripts\python.exe -c "import torch; print('GPU ready:', torch.cuda.is_available())"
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
