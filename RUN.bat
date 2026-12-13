@echo off
setlocal EnableExtensions
title TUF Music RGB v6.2
cd /d "%~dp0"

if not exist "%~dp0TUF_Music_RGB.py" goto :NO_EXTRACT

set "PY_EXE="
if exist "%~dp0python_path.txt" (
    set /p SAVED_PY=<"%~dp0python_path.txt"
    if exist "%SAVED_PY%" set "PY_EXE=%SAVED_PY%"
)
if defined PY_EXE goto :CHECK_MODS

if exist "%LOCALAPPDATA%\TUFMusicRGB\python_path.txt" (
    set /p SAVED_PY=<"%LOCALAPPDATA%\TUFMusicRGB\python_path.txt"
    if exist "%SAVED_PY%" set "PY_EXE=%SAVED_PY%"
)
if defined PY_EXE goto :CHECK_MODS

for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    "C:\Program Files\Python312\python.exe"
    "C:\Program Files\Python313\python.exe"
) do (
    if exist "%%~P" set "PY_EXE=%%~P"
    if defined PY_EXE goto :CHECK_MODS
)

for /f "usebackq delims=" %%P in (`py -3 -c "import sys; print(sys.executable)" 2^>nul`) do (
    echo "%%~P" | findstr /I "WindowsApps" >nul
    if errorlevel 1 set "PY_EXE=%%~P"
    if defined PY_EXE goto :CHECK_MODS
)

:CHECK_MODS
if not defined PY_EXE goto :RUN_SETUP
"%PY_EXE%" -c "import tkinter, numpy, soundcard" >nul 2>&1
if errorlevel 1 goto :RUN_SETUP

"%PY_EXE%" "%~dp0TUF_Music_RGB.py"
if not errorlevel 1 exit /b 0
echo.
echo [ERROR] TUF Music RGB exited with an error. Try running SETUP.bat to repair dependencies.
pause
exit /b 1

:RUN_SETUP
if not exist "%~dp0SETUP.bat" goto :NO_SETUP
echo [INFO] First-time setup needed - launching SETUP.bat automatically...
call "%~dp0SETUP.bat"
exit /b 0

:NO_SETUP
echo [ERROR] Python 3.10+ or required libraries not found. Please run SETUP.bat first.
pause
exit /b 1

:NO_EXTRACT
echo [ERROR] Please extract the ZIP file first, then run SETUP.bat.
pause
exit /b 1
