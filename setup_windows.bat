@echo off
REM ============================================================
REM  setup_windows.bat - double-click to prepare this project.
REM  1. Finds Python 3.15 (or 3.14 / 3.13 / 3.12 as fallback)
REM  2. Creates a private environment in .venv (ignores Anaconda)
REM  3. Installs the libraries from requirements.txt
REM  4. Tells VS Code to use that environment
REM  Everything is written to setup_log.txt as well.
REM ============================================================
chcp 65001 >nul
cd /d "%~dp0"
set "LOG=%~dp0setup_log.txt"
set "DONE="

echo Setting up the apnea project... this can take 2-3 minutes.
echo === Setup log %date% %time% === > "%LOG%"

echo. >> "%LOG%"
echo [1] The "python" that Windows finds first (this may be Anaconda): >> "%LOG%"
where python >> "%LOG%" 2>&1
python --version >> "%LOG%" 2>&1

echo. >> "%LOG%"
echo [2] Pythons known to the py launcher: >> "%LOG%"
py -0p >> "%LOG%" 2>&1
py list >> "%LOG%" 2>&1

echo. >> "%LOG%"
echo [3] Building the project environment: >> "%LOG%"
for %%V in (3.15 3.14 3.13 3.12) do (
    if not defined DONE call :try %%V
)

if not defined DONE (
    echo. >> "%LOG%"
    echo FAILED: no Python 3.12-3.15 could install the libraries. >> "%LOG%"
    echo Install Python 3.12 from python.org and run this file again. >> "%LOG%"
    goto show
)

echo. >> "%LOG%"
echo [4] Telling VS Code to use .venv >> "%LOG%"
if not exist .vscode mkdir .vscode
> .vscode\settings.json echo {
>> .vscode\settings.json echo   "python.defaultInterpreterPath": "${workspaceFolder}\\.venv\\Scripts\\python.exe",
>> .vscode\settings.json echo   "python.terminal.activateEnvironment": true,
>> .vscode\settings.json echo   "terminal.integrated.defaultProfile.windows": "Command Prompt"
>> .vscode\settings.json echo }

echo. >> "%LOG%"
echo ===================================================== >> "%LOG%"
echo SUCCESS: the project uses Python %DONE% from .venv >> "%LOG%"
.venv\Scripts\python.exe --version >> "%LOG%" 2>&1
echo Next: open this folder in VS Code, open a NEW terminal, >> "%LOG%"
echo and type:  python --version >> "%LOG%"
echo ===================================================== >> "%LOG%"

:show
type "%LOG%"
echo.
pause
exit /b

REM ---------- try one Python version ----------
:try
py -%1 -c "import sys" >nul 2>&1
if errorlevel 1 (
    echo   Python %1: not installed >> "%LOG%"
    exit /b
)
echo   Python %1: found, creating .venv ... >> "%LOG%"
echo Trying Python %1 ...
if exist .venv rmdir /s /q .venv
py -%1 -m venv .venv >> "%LOG%" 2>&1
if errorlevel 1 (
    echo   Python %1: could not create .venv >> "%LOG%"
    exit /b
)
.venv\Scripts\python.exe -m pip install --upgrade pip >> "%LOG%" 2>&1
.venv\Scripts\python.exe -m pip install -r requirements.txt >> "%LOG%" 2>&1
if errorlevel 1 (
    echo   Python %1: library install FAILED, trying an older version >> "%LOG%"
    exit /b
)
.venv\Scripts\python.exe -c "import numpy, scipy, matplotlib, serial, sounddevice; print('  All 5 libraries import OK')" >> "%LOG%" 2>&1
if errorlevel 1 (
    echo   Python %1: libraries installed but do not import >> "%LOG%"
    exit /b
)
set "DONE=%1"
exit /b
