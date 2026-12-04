@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    echo Python Launcher ^(py^) is required.
    exit /b 1
)
py -3 -m pip install -e ".[dev]"
if errorlevel 1 exit /b 1
py -3 -m PyInstaller --noconfirm --clean cc-session-keeper.spec
if errorlevel 1 exit /b 1
echo Build complete: dist\cc-session-keeper\cc-session-keeper.exe
endlocal
