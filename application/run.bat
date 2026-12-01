@echo off
REM LogSight - double-click to install what is missing and start the app.
REM Needs Python 3.10 (python.org) and, only to rebuild the dashboard, Node.js 22.
setlocal
cd /d "%~dp0"
title LogSight

set "VENV_PY=.venv\Scripts\python.exe"

if exist "%VENV_PY%" (
    "%VENV_PY%" -c "import sys" >nul 2>nul
    if errorlevel 1 (
        echo [logsight] The existing .venv is broken; recreating it...
        rmdir /s /q .venv
    )
)

if not exist "%VENV_PY%" (
    echo [logsight] Creating the Python environment in .venv ...
    py -3.10 -m venv .venv >nul 2>nul
    if not exist "%VENV_PY%" python -m venv .venv
    if not exist "%VENV_PY%" (
        echo [logsight] Python 3.10 was not found. Install it from https://www.python.org/downloads/release/python-31011/
        echo [logsight] and tick "Add python.exe to PATH", then run this file again.
        pause
        exit /b 1
    )
)

"%VENV_PY%" launch.py %*
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
    echo.
    echo [logsight] Stopped with exit code %CODE%.
    pause
)
exit /b %CODE%
