@echo off
REM LogSight research track (Windows).
REM   research.bat setup       create .venv and install requirements.txt
REM   research.bat pipeline    run the full experiment (run_pipeline.py, extra args passed on)
REM   research.bat logsight    v2 engine: --dataset bgl --stage score|evaluate|all
REM   research.bat parity      app vs research score parity on a 50k sample
REM   research.bat notebooks   open JupyterLab in notebooks\
setlocal
cd /d "%~dp0"
set "VENV_PY=.venv\Scripts\python.exe"
set "CMD=%~1"
if "%CMD%"=="" set "CMD=help"

if /i "%CMD%"=="help" (
    echo Usage: research.bat [setup ^| pipeline ^| notebooks]
    echo   setup      create .venv and install requirements.txt
    echo   pipeline   run the full experiment; e.g. research.bat pipeline --list
    echo   notebooks  open JupyterLab on the notebooks folder
    pause
    exit /b 0
)

if not exist "%VENV_PY%" (
    echo [research] Creating the Python environment in .venv ...
    py -3.10 -m venv .venv >nul 2>nul
    if not exist "%VENV_PY%" python -m venv .venv
    if not exist "%VENV_PY%" (
        echo [research] Python 3.10 was not found. Install it from python.org and try again.
        pause
        exit /b 1
    )
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r requirements.txt || (pause & exit /b 1)
)

if /i "%CMD%"=="setup" (
    "%VENV_PY%" -m pip install -r requirements.txt
    exit /b %ERRORLEVEL%
)
if /i "%CMD%"=="pipeline" (
    "%VENV_PY%" run_pipeline.py %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %ERRORLEVEL%
)
if /i "%CMD%"=="logsight" (
    "%VENV_PY%" logsight_run.py %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %ERRORLEVEL%
)
if /i "%CMD%"=="parity" (
    "%VENV_PY%" scripts\parity_check.py %2
    exit /b %ERRORLEVEL%
)
if /i "%CMD%"=="notebooks" (
    "%VENV_PY%" -m jupyter lab --notebook-dir=notebooks
    exit /b %ERRORLEVEL%
)
echo [research] Unknown command "%CMD%". Run research.bat help.
exit /b 1
