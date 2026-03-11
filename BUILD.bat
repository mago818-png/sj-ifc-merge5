@echo off
title IFCmerge Build
echo.
echo  IFCmerge v2.0 - Windows Build
echo  ================================
echo.

REM Check Python
python --version >nul 2>&1
IF ERRORLEVEL 1 (
    echo  ERROR: Python not found.
    echo  Please install Python 3.9+ from https://python.org
    echo  Make sure to tick "Add Python to PATH" during install.
    pause
    exit /b 1
)

REM Run PowerShell build script
echo  Running build script...
echo.
powershell -ExecutionPolicy Bypass -File build_windows.ps1

echo.
pause
