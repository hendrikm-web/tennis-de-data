@echo off
setlocal
set "APP_DIR=%~dp0"
set "VENV_DIR=%APP_DIR%.venv"
set "PYTHON=%VENV_DIR%\Scripts\python.exe"
set "SETUP_MARKER=%VENV_DIR%\.setup-complete"

cd /d "%APP_DIR%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$url='http://127.0.0.1:8000'; try { $r=Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { Start-Process $url; exit 0 } } catch {}; exit 1"
if not errorlevel 1 goto finished

if not exist "%PYTHON%" (
    echo First-time setup: creating a local Python environment...
    py -3 -m venv "%VENV_DIR%"
    if errorlevel 1 goto setup_failed
)

if not exist "%SETUP_MARKER%" (
    echo Installing application dependencies and Chromium...
    "%PYTHON%" -m pip install -e .
    if errorlevel 1 goto setup_failed
    "%PYTHON%" -m playwright install chromium
    if errorlevel 1 goto setup_failed
    type nul > "%SETUP_MARKER%"
)

echo Starting the local application...
start "Tennis.de Datenabruf" /D "%APP_DIR%" "%PYTHON%" -m uvicorn tennis_de_data.main:app --host 127.0.0.1 --port 8000

powershell -NoProfile -ExecutionPolicy Bypass -Command "$url='http://127.0.0.1:8000'; $deadline=(Get-Date).AddSeconds(30); do { try { $r=Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { Start-Process $url; exit 0 } } catch {}; Start-Sleep -Seconds 1 } while ((Get-Date) -lt $deadline); Write-Error 'The application did not start. Check the server window.'; exit 1"
if errorlevel 1 goto startup_failed
goto finished

:setup_failed
echo Setup failed. Check that Python 3.11 or newer is installed and that you have internet access.
pause
exit /b 1

:startup_failed
pause
exit /b 1

:finished
endlocal
