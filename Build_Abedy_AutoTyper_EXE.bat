@echo off
setlocal
cd /d "%~dp0"

set "PY_CMD="
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if %errorlevel%==0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
        if %errorlevel%==0 set "PY_CMD=python"
    )
)
if not defined PY_CMD (
    echo Python 3.10+ was not found. Install Python from https://www.python.org/downloads/windows/
    pause
    exit /b 1
)

echo Using %PY_CMD%...
%PY_CMD% -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo Installing PyInstaller...
    %PY_CMD% -m pip install --upgrade pyinstaller
    if errorlevel 1 goto :fail
)

set "ICON_ARGS="
if exist "assets\abedy_autotyper.ico" (
    set "ICON_ARGS=--icon assets\abedy_autotyper.ico --add-data assets\abedy_autotyper.ico;assets"
)

set "VER_ARGS="
if exist "version_info.txt" (
    set "VER_ARGS=--version-file version_info.txt"
)

echo Building dist\AbedyAutoTyper.exe...
%PY_CMD% -m PyInstaller --noconfirm --clean --onefile --windowed %ICON_ARGS% %VER_ARGS% --name AbedyAutoTyper AbedyAutoTyper.py
if errorlevel 1 goto :fail

echo.
echo Build succeeded: dist\AbedyAutoTyper.exe
pause
exit /b 0

:fail
echo.
echo Build failed. Check that Python, pip, and PyInstaller are working properly.
pause
exit /b 1
