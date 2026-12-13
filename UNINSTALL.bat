@echo off
title TUF Music RGB - Uninstall
del /Q "%USERPROFILE%\Desktop\TUF Music RGB.lnk" >nul 2>&1
del /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\TUF Music RGB.lnk" >nul 2>&1
if exist "%LOCALAPPDATA%\TUFMusicRGB" rmdir /S /Q "%LOCALAPPDATA%\TUFMusicRGB"
echo TUF Music RGB has been uninstalled.
pause
