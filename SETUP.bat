@echo off
setlocal EnableExtensions EnableDelayedExpansion
title TUF Music RGB v6.2 - Universal Auto-Setup
color 0B
cd /d "%~dp0"

echo ====================================================================
echo   TUF MUSIC RGB v6.2  ^|  FULLY AUTOMATIC ZERO-CLICK SETUP
echo   by Infinite Studio  ^|  Installs Runtime, Libraries ^& Calibration
echo ====================================================================
echo.

REM 1. Guard against running SETUP.bat directly inside an unextracted ZIP
if not exist "%~dp0TUF_Music_RGB.py" goto :NOT_EXTRACTED
if not exist "%~dp0TUF_Keyboard.py" goto :NOT_EXTRACTED
if not exist "%~dp0TUF_Hardware_Wizard.py" goto :NOT_EXTRACTED

REM 2. Auto-elevate to Administrator cleanly via ShellExecute RunAs
net session >nul 2>&1
if not errorlevel 1 goto :ADMIN_OK
if /i "%~1"=="--no-elevate" goto :ADMIN_OK

echo [INFO] Requesting Administrator permission for automatic setup...
set "TUF_SELF=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath $env:TUF_SELF -ArgumentList '--no-elevate' -Verb RunAs" >nul 2>&1
if not errorlevel 1 exit /b 0
echo [WARN] Continuing without Administrator permission. Hardware detection may be limited.
echo.

:ADMIN_OK
REM 3. Auto-install Microsoft Visual C++ Redistributable x64 if missing
echo [1/5] Checking Microsoft Visual C++ Runtime x64...
if exist "%SystemRoot%\System32\vcruntime140_1.dll" goto :VC_OK

echo [INFO] Visual C++ Runtime missing. Downloading and installing automatically...
set "VC_INST=%TEMP%\tuf_vc_redist_x64.exe"
if exist "%VC_INST%" del /f /q "%VC_INST%" >nul 2>&1
call :DOWNLOAD_FILE "https://aka.ms/vs/17/release/vc_redist.x64.exe" "%VC_INST%"
if not exist "%VC_INST%" goto :VC_WARN
start /wait "" "%VC_INST%" /install /quiet /norestart
del /f /q "%VC_INST%" >nul 2>&1
echo [OK] Visual C++ Runtime installation complete.
goto :VC_DONE

:VC_OK
echo [OK] Visual C++ Runtime already installed.
goto :VC_DONE

:VC_WARN
echo [WARN] Could not download Visual C++ Runtime. Continuing setup...

:VC_DONE
echo.

REM 4. Detect REAL Python 3.10+ with Tcl/Tk (skips WindowsApps fake stub)
echo [2/5] Checking Python 3.10+ with Tcl/Tk GUI support...
set "PY_EXE="
call :FIND_PYTHON
if defined PY_EXE goto :PYTHON_READY

echo [INFO] Real Python 3.10+ with Tcl/Tk was not found.
echo        Automatically downloading and installing Python 3.12.10 64-bit...
echo        Please wait 30-60 seconds - everything runs silently.
echo.

set "PY_INST=%TEMP%\tuf_python_3.12.10_amd64.exe"
if exist "%PY_INST%" del /f /q "%PY_INST%" >nul 2>&1
call :DOWNLOAD_FILE "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" "%PY_INST%"
if not exist "%PY_INST%" goto :TRY_WINGET

echo [INFO] Installing Python 3.12.10 with pip and Tcl/Tk...
start /wait "" "%PY_INST%" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_pip=1 Include_tcltk=1 Include_launcher=1
del /f /q "%PY_INST%" >nul 2>&1

call :FIND_PYTHON
if defined PY_EXE goto :PYTHON_READY

:TRY_WINGET
where winget >nul 2>&1
if errorlevel 1 goto :PYTHON_FAILED
echo [INFO] Trying Windows Package Manager for Python 3.12...
winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
call :FIND_PYTHON
if defined PY_EXE goto :PYTHON_READY

:PYTHON_FAILED
echo.
echo [ERROR] Automatic Python installation could not complete.
echo         Check your internet connection, or install Python 3.12 from:
echo         https://www.python.org/downloads/windows/
echo         Make sure to check "Add python.exe to PATH", then run SETUP.bat again.
echo.
pause
exit /b 1

:PYTHON_READY
echo [OK] Verified Python: "%PY_EXE%"
for %%F in ("%PY_EXE%") do set "PY_DIR=%%~dpF"
set "PYW_EXE=%PY_DIR%pythonw.exe"
if not exist "%PYW_EXE%" set "PYW_EXE=%PY_EXE%"
echo.

REM 5. Auto-install and verify required Python libraries
echo [3/5] Installing required Python libraries - numpy and soundcard...
"%PY_EXE%" -m ensurepip --upgrade >nul 2>&1
"%PY_EXE%" -m pip install --upgrade pip --disable-pip-version-check >nul 2>&1
"%PY_EXE%" -m pip install --upgrade --only-binary=:all: numpy "soundcard>=0.4.5" --disable-pip-version-check
if not errorlevel 1 goto :DEPS_CORE_OK

echo [INFO] Retrying library installation with standard resolver...
"%PY_EXE%" -m pip install --upgrade numpy "soundcard>=0.4.5" --disable-pip-version-check
if not errorlevel 1 goto :DEPS_CORE_OK

echo.
echo [ERROR] Failed to install required Python libraries - numpy and soundcard.
echo         Please check your internet connection and run SETUP.bat again.
echo.
pause
exit /b 1

:DEPS_CORE_OK
echo [INFO] Installing optional AI vocal enhancer - onnxruntime...
"%PY_EXE%" -m pip install --upgrade onnxruntime --disable-pip-version-check >nul 2>&1
if errorlevel 1 goto :ORT_SKIP
echo [OK] Optional onnxruntime installed.
goto :VERIFY_MODS

:ORT_SKIP
echo [INFO] Optional onnxruntime skipped - core DSP engine is 100%% ready.

:VERIFY_MODS
"%PY_EXE%" -c "import tkinter, numpy, soundcard; print('[OK] Verified: tkinter, numpy ' + numpy.__version__ + ', soundcard')"
if not errorlevel 1 goto :MODS_OK

echo [WARN] Core module check failed - attempting automatic repair...
"%PY_EXE%" -m pip install --force-reinstall --no-cache-dir numpy "soundcard>=0.4.5" --disable-pip-version-check
"%PY_EXE%" -c "import tkinter, numpy, soundcard; print('[OK] Repair succeeded')"
if not errorlevel 1 goto :MODS_OK

echo [ERROR] Module verification still failed. Check antivirus or internet connection.
pause
exit /b 1

:MODS_OK
echo.

REM 6. Copy application files and create Admin shortcuts via clean temp PowerShell script
echo [4/5] Installing TUF Music RGB v6.2 to "%LOCALAPPDATA%\TUFMusicRGB"...
set "DEST=%LOCALAPPDATA%\TUFMusicRGB"
if not exist "%DEST%" mkdir "%DEST%"

copy /Y "%~dp0TUF_Music_RGB.py" "%DEST%\" >nul
copy /Y "%~dp0TUF_Keyboard.py" "%DEST%\" >nul
copy /Y "%~dp0TUF_Hardware_Wizard.py" "%DEST%\" >nul
copy /Y "%~dp0tuf_music_rgb.ico" "%DEST%\" >nul
copy /Y "%~dp0tuf_music_rgb.png" "%DEST%\" >nul
copy /Y "%~dp0RUN.bat" "%DEST%\" >nul
copy /Y "%~dp0UNINSTALL.bat" "%DEST%\" >nul
copy /Y "%~dp0README.txt" "%DEST%\" >nul

>"%DEST%\python_path.txt" echo %PY_EXE%
>"%DEST%\pythonw_path.txt" echo %PYW_EXE%

set "PS_LNK=%TEMP%\tuf_create_shortcuts.ps1"
>"%PS_LNK%" echo $ws = New-Object -ComObject WScript.Shell
>>"%PS_LNK%" echo $d = Join-Path $env:LOCALAPPDATA 'TUFMusicRGB'
>>"%PS_LNK%" echo $i = Join-Path $d 'tuf_music_rgb.ico'
>>"%PS_LNK%" echo $pyw = $env:PYW_EXE
>>"%PS_LNK%" echo $targets = @((Join-Path ([Environment]::GetFolderPath('Desktop')) 'TUF Music RGB.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'TUF Music RGB.lnk'))
>>"%PS_LNK%" echo foreach ($lnk in $targets) {
>>"%PS_LNK%" echo   $s = $ws.CreateShortcut($lnk)
>>"%PS_LNK%" echo   $s.TargetPath = $pyw
>>"%PS_LNK%" echo   $s.Arguments = '"' + (Join-Path $d 'TUF_Music_RGB.py') + '"'
>>"%PS_LNK%" echo   $s.WorkingDirectory = $d
>>"%PS_LNK%" echo   $s.IconLocation = $i + ',0'
>>"%PS_LNK%" echo   $s.Save()
>>"%PS_LNK%" echo   $b = [System.IO.File]::ReadAllBytes($lnk)
>>"%PS_LNK%" echo   $b[0x15] = $b[0x15] -bor 0x20
>>"%PS_LNK%" echo   [System.IO.File]::WriteAllBytes($lnk, $b)
>>"%PS_LNK%" echo }

powershell -NoProfile -ExecutionPolicy Bypass -File "%PS_LNK%"
del /f /q "%PS_LNK%" >nul 2>&1
echo [OK] Desktop and Start Menu shortcuts created with Run as Administrator enabled.
echo.

REM 7. Verify installed app scripts before launching Wizard GUI
echo [5/5] Verifying installed files and launching Calibration Wizard...
"%PY_EXE%" -c "import sys; sys.path.insert(0, r'%DEST%'); import TUF_Keyboard, TUF_Hardware_Wizard; print('[OK] Calibration Wizard ready')"
if errorlevel 1 goto :WIZARD_IMPORT_ERR

start "" /D "%DEST%" "%PYW_EXE%" "%DEST%\TUF_Hardware_Wizard.py" --launch-app
echo.
echo [DONE] Setup complete! The Calibration Wizard is opening now.
echo        Watch your physical keyboard to confirm RGB colors!
ping -n 4 127.0.0.1 >nul
exit /b 0

:WIZARD_IMPORT_ERR
echo.
echo [ERROR] Installed app files failed self-check. See the error message above.
pause
exit /b 1

REM ====================================================================
REM Helper: Download file cleanly using curl.exe with PowerShell fallback
REM ====================================================================
:DOWNLOAD_FILE
set "DL_URL=%~1"
set "DL_OUT=%~2"
where curl.exe >nul 2>&1
if not errorlevel 1 curl.exe -L --fail --retry 2 -o "%DL_OUT%" "%DL_URL%"
if exist "%DL_OUT%" exit /b 0
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri $env:DL_URL -OutFile $env:DL_OUT"
exit /b 0

REM ====================================================================
REM Helper: Locate real Python 3.10+ with tkinter - skips WindowsApps stub
REM ====================================================================
:FIND_PYTHON
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
    "C:\Program Files\Python312\python.exe"
    "C:\Program Files\Python313\python.exe"
    "C:\Program Files\Python311\python.exe"
    "C:\Program Files\Python310\python.exe"
    "C:\Python312\python.exe"
    "C:\Python313\python.exe"
    "C:\Python311\python.exe"
) do (
    if exist "%%~P" call :TEST_PY "%%~P"
    if defined PY_EXE exit /b 0
)

for /f "usebackq delims=" %%P in (`py -3 -c "import sys; print(sys.executable)" 2^>nul`) do (
    call :TEST_PY "%%~P"
    if defined PY_EXE exit /b 0
)

for /f "usebackq delims=" %%P in (`where python 2^>nul`) do (
    call :TEST_PY "%%~P"
    if defined PY_EXE exit /b 0
)
exit /b 0

:TEST_PY
set "CAND=%~1"
if not exist "%CAND%" exit /b 1
echo "%CAND%" | findstr /I "WindowsApps" >nul
if not errorlevel 1 exit /b 1
"%CAND%" -c "import sys, tkinter; assert sys.version_info >= (3, 10)" >nul 2>&1
if errorlevel 1 exit /b 1
set "PY_EXE=%CAND%"
exit /b 0

:NOT_EXTRACTED
echo ====================================================================
echo   PLEASE EXTRACT THE ZIP FILE FIRST
echo ====================================================================
echo.
echo   It looks like you double-clicked SETUP.bat inside the ZIP preview.
echo   Windows hides the other app files until the ZIP is extracted.
echo.
echo   HOW TO FIX:
echo     1. Close this window.
echo     2. Right-click TUF_Music_RGB_v6.2.zip.
echo     3. Click Extract All and extract to a normal folder.
echo     4. Open the extracted folder and double-click SETUP.bat.
echo.
pause
exit /b 1
