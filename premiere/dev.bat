@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "PATH=%~dp0node;%PATH%"
set "npm_config_cache=%~dp0node\cache"
set "npm_config_update_notifier=false"

where node.exe >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Khong tim thay Node.js trong premiere\node hoac tren may.
  pause
  exit /b 1
)
if not exist "node_modules\vite\package.json" (
  echo [INFO] Dang cai thu vien vao premiere\node_modules ...
  call npm ci || goto :failed
)

if "%~1"=="" goto :usage
if /I "%~1"=="build" goto :build
if /I "%~1"=="qa" goto :qa
if /I "%~1"=="package" goto :package
echo [ERROR] Tuy chon khong hop le: %~1
goto :usage_error

:build
call npm run build || goto :failed
echo.
echo [PASS] Panel nam tai: %~dp0dist\manifest.json
exit /b 0

:qa
call npm run qa || goto :failed
echo [PASS] Tat ca kiem tra da dat.
exit /b 0

:package
call npm run qa || goto :failed
call npm run package || goto :failed
exit /b 0

:failed
echo [FAIL] Khong thanh cong. Xem noi dung phia tren.
exit /b 1

:usage_error
set "EXIT_CODE=2"
:usage
echo.
echo   dev.bat build     Build panel vao premiere\dist
echo   dev.bat qa        Chay lint, kiem tra kieu, test va build
echo   dev.bat package   Tao file cai .ccx trong premiere\release
echo.
if not defined EXIT_CODE pause
exit /b %EXIT_CODE%
