@echo off
title Install NVIDIA GPU support
cd /d "%~dp0"
where nvidia-smi >nul 2>&1
if errorlevel 1 goto nodriver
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
rem cu130 supports RTX 50-series but not GTX 10-series and older; cu126 is the other way round.
call :install cu130
if not errorlevel 1 goto end
echo.
echo That build does not work with this graphics card or driver. Trying the one for older cards...
call :install cu126
if not errorlevel 1 goto end
echo.
echo ERROR: PyTorch cannot use this graphics card. Update the NVIDIA driver and run this again.
echo Until then the bot may fail to start. To go back to the CPU version, delete the venv folder and run run.bat.
goto end

:install
echo Installing the %1 build of PyTorch (a download of several GB)...
venv\Scripts\python.exe -m pip install --force-reinstall torch torchvision --index-url https://download.pytorch.org/whl/%1
if errorlevel 1 exit /b 1
rem Run a real calculation: is_available() is also True for cards this build has no code for.
venv\Scripts\python.exe -c "import torch; x = torch.rand(64, 64, device='cuda'); (x @ x).sum().item(); print('GPU ready:', torch.cuda.get_device_name(0))"
if errorlevel 1 exit /b 1
exit /b 0

:nodriver
echo.
echo ERROR: No NVIDIA driver found. Install it from nvidia.com first. Without an NVIDIA card, just use run.bat.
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
