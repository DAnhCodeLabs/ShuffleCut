@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "PY=%~dp0python\python.exe"
set "PYTHONDONTWRITEBYTECODE=1"
set "EXIT_CODE=0"

if /I "%~1"=="setup" goto :setup
if not exist "%PY%" (
    echo [ERROR] Chua co Python rieng cua du an. Hay chay: dev.bat setup
    pause
    exit /b 1
)

if "%~1"=="" goto :usage
if /I "%~1"=="menu" goto :menu
if /I "%~1"=="remove-menu" goto :remove_menu
if /I "%~1"=="test" goto :test
if /I "%~1"=="qa" goto :qa
if /I "%~1"=="run" goto :run
echo [ERROR] Tuy chon khong hop le: %~1
set "EXIT_CODE=2"
goto :usage

:setup
py -3.14 scripts\setup_python.py
goto :done

:menu
"%PY%" scripts\install_resolve_menu.py
goto :done

:remove_menu
"%PY%" scripts\install_resolve_menu.py --remove
goto :done

:run
"%PY%" scripts\run_external.py
goto :done

:test
"%PY%" -m unittest discover -s tests
goto :done

:qa
"%PY%" -m ruff check src tests scripts --no-cache || goto :failed
"%PY%" -m mypy --cache-dir=nul || goto :failed
"%PY%" -m unittest discover -s tests || goto :failed
echo [PASS] Tat ca kiem tra da dat.
exit /b 0

:done
exit /b %ERRORLEVEL%

:failed
echo [FAIL] Kiem tra that bai. Xem noi dung phia tren.
exit /b 1

:usage
echo.
echo   dev.bat setup         Tao Python rieng trong davinci\python
echo   dev.bat menu          Them ShuffleCut vao Workspace ^> Scripts cua Resolve
echo   dev.bat remove-menu   Go ShuffleCut khoi menu do
echo   dev.bat test          Chay test
echo   dev.bat qa            Chay ruff, mypy va test
echo   dev.bat run           Chay ngoai Resolve ^(chi ban Studio^)
echo.
if "%~1"=="" pause
exit /b %EXIT_CODE%
